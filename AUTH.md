# ROUNDLAB 登录和权限代码导读

可以沿着「注册 → 刷新网页 → 问教练 → 保存训练 → 退出」读源码。浏览器与 API 通过同一个 Nginx 地址通信，FastAPI 负责验证身份，PostgreSQL 保存账号、登录会话和数据归属。

## 账号初始化

普通玩家直接注册即可。首次部署的管理员在注册页填入一次性导入码，已经注册的玩家也可以在右上角「账号设置」里激活。签发导入码后，在 Windows 用户目录下打开 `.roundlab/owner-code.txt`。导入成功后文件里的旧码失效。

新环境由部署者在 Windows 项目根目录运行下面的命令。脚本使用 SSH 连接部署目录为 `~/projects/sf6-agent` 的虚拟机，目标容器须已启动。

```powershell
python scripts/provision_owner.py 用户名@虚拟机地址
```

本机脚本用 `secrets.token_urlsafe(24)` 生成导入码，文件保存在项目以外，传给部署命令的是 SHA-256 摘要。数据库的 `owner_setup` 只有一个有效位置。已有管理员时，签发命令会拒绝再次初始化。[签发脚本](scripts/provision_owner.py) · [服务端初始化](services/api/app/setup_owner.py)

## 1. 从页面到数据库

| 操作 | 前端入口 | 接口 | 后端函数 |
| --- | --- | --- | --- |
| 打开网站、刷新 | AccountGate | GET /api/v1/auth/me | me |
| 创建账号 | SignIn.submit | POST /api/v1/auth/register | register |
| 登录 | SignIn.submit | POST /api/v1/auth/login | login |
| 认领旧数据 | AccountMenu.activate | POST /api/v1/auth/activate | activate、claim_legacy |
| 查看玩家列表 | AccountMenu.show | GET /api/v1/auth/accounts | require_admin、accounts |
| 停用、恢复 | AccountMenu.change | PATCH /api/v1/auth/accounts/{account_id} | require_admin、set_enabled |
| 退出 | AccountMenu.logout | POST /api/v1/auth/logout | logout |

### React 怎样决定显示哪一页

`Page` 把 `Workspace` 放进 `AccountGate`。页面第一次渲染时会话状态是 `null`，此时显示加载提示。组件挂载后的 `useEffect` 发起 `GET /auth/me`。完整路径由 `api.js` 给相对路径加上 `/api/v1` 前缀。

- 服务端返回 `user: null` 时，页面显示 `SignIn`。
- 返回账号对象时，页面把它交给 `Workspace`，此时才加载录像、训练和聊天列表。
- `Workspace` 用账号 ID 作为 React 的 `key`。退出或切换账号时，原组件的播放器、对话和草稿状态随组件卸载而释放。
- 普通请求和上传分别采用 fetch 和 XMLHttpRequest。两处都会在业务请求遇到 401 时触发 `roundlab-expired` 事件，页面回到登录表单。登录接口的 401 在表单内显示错误。跨标签页通过 localStorage 的时间戳通知刷新。

[页面入口](services/web/app/page.js) · [账号组件](services/web/app/account.js) · [请求封装](services/web/app/api.js)

### 为什么注册和登录共用一套校验

`Registration` 继承 `Credentials`，增加可选的 `setup_code`。注册和登录都把用户名做 Unicode NFKC 规范化，写入时同时保存展示名 `username` 和查询键 `username_key`。查询键用 `casefold()` 统一大小写，所以 Player 和 player 指向同一账号。数据库唯一约束处理同时注册的情况，重复用户名返回 409。

密码允许 8 至 128 位，保留首尾空格，拒绝全空白。Pydantic 的 `SecretStr` 让常规对象展示隐藏密码。FastAPI 的校验错误处理器另外精简了账号接口的错误响应，避免把原始输入带进响应体。[请求校验](services/api/app/auth.py) · [错误处理](services/api/app/main.py)

### 密码怎么存、怎么核对

`password_hash()` 注册时生成 16 字节随机盐，登录时从数据库保存的字符串取出原盐。两次都调用 `derive()`。

```python
key = hashlib.scrypt(
    password.encode(), salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024
)
return f"scrypt-v1:{salt.hex()}:{key.hex()}"
```

第一个字段标记参数版本，后两段分别是盐和派生结果。随机盐让两个选择相同密码的玩家得到不同的保存值。登录时用同一个盐重新计算，通过 `hmac.compare_digest` 比较结果。scrypt 的计算交给 `asyncio.to_thread`，信号量限制每个 API 进程同时进行两次计算，让事件循环继续服务其他请求。

## 2. 登录状态怎样跨请求保留

| 数据表 | 关键字段 | 用途 |
| --- | --- | --- |
| accounts | id、username_key、password_hash、role、enabled | 身份、密码校验、角色和账号状态 |
| login_sessions | token_hash、account_id、expires_at | 一个账号可以有多个登录会话 |
| owner_setup | singleton、code_hash | 首次管理员激活 |
| conversations、recordings、training、agent_runs | owner_id | 每类业务数据的所有者 |

`issue_session()` 生成 32 字节随机令牌。浏览器接收名为 `roundlab_session` 的 HttpOnly Cookie，数据库保存令牌的 SHA-256 摘要和到期时间。有效期固定 7 天，重新登录会替换当前浏览器的旧会话。密码来自用户输入，使用带盐的 scrypt。会话令牌来自高熵随机数，使用快速摘要便于按主键查询。

`authenticate()` 在 FastAPI 启动时通过 `app.middleware("http")` 注册。每次 API 请求都从 Cookie 取令牌，查询对应账号，同时要求会话仍有效且账号已启用。通过后将用户 ID 写入 `request.state.user_id`。这个值只在当前请求中生效，多位用户同时问教练也各自持有独立身份。

`HttpOnly` 限制网页脚本读取 Cookie，`SameSite=Lax` 约束跨站发送。服务端还检查浏览器写请求携带的 Origin。默认部署使用 HTTP，连接没有 TLS 加密。通过 HTTPS 访问并让服务端识别 HTTPS 协议时，Cookie 会启用 Secure。

[数据库结构](services/api/app/storage.py) · [登录会话](services/api/app/auth.py) · [Nginx 转发与请求限频](services/web/nginx.conf)

## 3. 权限分两层执行

| 操作 | 未登录 | 玩家 | 管理员 |
| --- | --- | --- | --- |
| 注册、登录、查看当前登录状态 | 可用 | 可用 | 可用 |
| 访问复盘和教练功能 | 401 | 本人数据 | 本人数据 |
| 查看账号列表、停用或恢复玩家 | 401 | 403 | 可用 |
| 读取其他人的录像、对话、训练 | 401 | 空结果或拒绝 | 空结果或拒绝 |

第一层是角色授权。管理员接口声明 `Depends(require_admin)`，FastAPI 在调用业务函数前检查当前账号的角色。普通注册的角色由数据库默认值决定。管理员列表只取 ID、名称、角色、启用状态和创建时间。修改状态的 SQL 要求目标角色为 player。

第二层是资源归属。以播放录像为例，浏览器请求的地址只包含录像 ID。后端还会带上由会话得到的账号 ID。

```sql
SELECT * FROM recordings WHERE id=$1 AND owner_id=$2
```

`$1` 对应录像 ID，`$2` 对应当前用户。两个条件都满足才会构造播放文件路径。编辑标记时，同一函数还会追加 `FOR UPDATE` 锁定这一行，再检查版本号。列表查询按所有者筛选。对话消息、教练问答和标记版本通过父对象归属隔离。[录像与训练](services/api/app/videos.py)

## 4. 跟着一次 Agent 对话读代码

例如玩家输入「我的训练进度怎么样？」。

1. 聊天页面发送 `conversation_id`、消息序号 `position` 和问题。选择录像后，还会带上 `recording_id`。账号身份由服务端登录会话提供。
2. `main.send_message()` 取出当前账号 ID，传给 `conversations.respond()`。它通过会话表关联消息并按所有者筛选，最多读取最近四轮上下文。
3. 训练进度问题走 `progress_summary()`，按当前账号查询最近十个训练计划和相应复测数据。战绩问题走 `history_answer()`，按账号分别汇总实战或演示。自由交流把该会话内的近期消息交给模型。
4. 带录像的问题先经 `get_recording()` 验证归属。已确认事件进入 `analyze_recording()`，由 LangGraph 在取证、统计和报告之间循环。传给模型的工具数据源已经限定在这次请求能读到的记录里。
5. 准备保存时再次核对录像标记版本。对话写入还要求所有者和上一次消息序号同时匹配。客户端重复发送同一条消息时，服务端可以返回已保存结果。并发产生不同问题时，冲突请求得到 409。
6. 点击「加入训练计划」时，`save_plan()` 按消息 ID 和所属会话的账号 ID 取回计划，再写入当前账号的训练表。相同消息的重复点击由唯一索引去重。

[聊天页面](services/web/app/chat.js) · [API 入口](services/api/app/main.py) · [对话与查询](services/api/app/conversations.py) · [复测历史](services/api/app/training.py) · [Agent 循环](services/api/app/agent.py)

## 5. 旧数据认领、退出与停用

旧版数据库没有账号，升级后旧记录的 `owner_id` 先保留为空。普通用户登录后按自己的 UUID 查询，旧数据会等到认领时才显示。

管理员激活用 `DELETE ... RETURNING` 消费一次性导入码。消费、角色更新、四张业务表中未分配记录的归属更新共用一个事务。发生错误时 PostgreSQL 回滚这些操作。历史消息和标记版本与父记录的关联继续有效。

退出登录会删除当前会话并清除该浏览器 Cookie。停用玩家会在同一事务中修改 enabled 并删除该账号的所有会话。已有页面在下一次需要身份的 API 请求时收到 401。恢复账号后玩家重新登录即可继续使用已有数据。

## 6. 怎么复验

在虚拟机项目目录运行下面的命令。集成测试创建临时数据库和临时录像目录，实际运行 FastAPI、PostgreSQL 和视频解析流程。脚本结束后清理临时资源。数据库连接账号需要具备创建测试库的权限。

```sh
docker compose exec -T api python - < scripts/test_auth.py
```

在 Windows 项目目录运行部署检查，可用 `--username` 指定自己的账号，密码通过终端隐藏输入。脚本结束前退出此次验证会话。

```powershell
.\.venv\Scripts\python.exe scripts/verify.py http://127.0.0.1:3000 --username 你的用户名
```

[权限集成测试](scripts/test_auth.py) · [部署检查](scripts/verify.py)
