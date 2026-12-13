'use client';

import { useState, useEffect } from 'react';
import { ArrowRight, Eye, EyeOff, LogOut, ShieldCheck, UserRound, LoaderCircle } from 'lucide-react';
import { request } from './api';
import { Dialog } from './dialogs';
import './account.css';

function SignIn({ setup, onLogin }) {
  const [register, setRegister] = useState(false);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setError('');
    const form = new FormData(e.currentTarget);
    const body = { username: form.get('username').trim(), password: form.get('password') };
    if (register && body.password !== form.get('confirm')) {
      setError('两次输入的密码不一致。');
      return;
    }
    const code = form.get('setup_code')?.trim();
    if (code) body.setup_code = code;
    setBusy(true);
    try {
      const user = await request(register ? '/auth/register' : '/auth/login', 'POST', body);
      onLogin(user);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="signIn">
      <section className="loginPanel">
        <div className="logo row">
          <span className="symbol">
            <i />
            <i />
            <i />
          </span>
          ROUND<span>LAB</span>
        </div>
        <h1>{register ? '创建玩家账号' : '欢迎回来'}</h1>
        <p className="muted">
          {register ? '保存对话、复盘记录和训练进度。' : '登录后继续和你的街霸 6 教练对话。'}
        </p>
        <form onSubmit={submit} key={String(register)}>
          <label>
            用户名
            <input
              autoComplete="username"
              required
              name="username"
              minLength={2}
              maxLength={32}
              placeholder={register ? '2–32 位，可用中文、字母、数字、_ 或 -' : '输入用户名'}
            />
          </label>
          <label>
            密码
            <span className="passwordBox">
              <input
                type={show ? 'text' : 'password'}
                autoComplete={register ? 'new-password' : 'current-password'}
                required
                name="password"
                minLength={8}
                maxLength={128}
                placeholder={register ? '至少 8 位' : '输入密码'}
              />
              <button
                className="icon"
                type="button"
                aria-label={show ? '隐藏密码' : '显示密码'}
                onClick={() => setShow(!show)}
              >
                {show ? <EyeOff size={17} /> : <Eye size={17} />}
              </button>
            </span>
          </label>
          {register && (
            <label>
              确认密码
              <input
                autoComplete="new-password"
                required
                name="confirm"
                type={show ? 'text' : 'password'}
                minLength={8}
                maxLength={128}
                placeholder="再次输入密码"
              />
            </label>
          )}
          {register && setup && (
            <label>
              管理员导入码（可选）
              <input
                name="setup_code"
                type="password"
                autoComplete="off"
                placeholder="仅用于首次导入旧数据"
              />
              <small>填写后将成为管理员并接收已有数据。普通玩家请留空。</small>
            </label>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="primary wide" disabled={busy}>
            {busy ? '请稍候…' : register ? '注册并登录' : '登录'}
            <ArrowRight size={17} />
          </button>
        </form>
        <div className="row authSwitch">
          <span>{register ? '已有账号？' : '第一次使用？'}</span>
          <button
            className="plain accent"
            disabled={busy}
            onClick={() => {
              setRegister(!register);
              setError('');
              setShow(false);
            }}
          >
            {register ? '去登录' : '注册账号'}
          </button>
        </div>
      </section>
    </main>
  );
}

export function AccountGate({ children }) {
  const [session, setSession] = useState(null);
  const [problem, setProblem] = useState('');
  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const result = await request('/auth/me');
        if (active) setSession(result);
      } catch (e) {
        if (active) setProblem(e.message);
      }
    }
    function expired() {
      if (active) setSession({ user: null, setup: false });
    }
    function changed(event) {
      if (event.key === 'roundlab-account') window.location.replace('/');
    }
    load();
    window.addEventListener('roundlab-expired', expired);
    window.addEventListener('storage', changed);
    return () => {
      active = false;
      window.removeEventListener('roundlab-expired', expired);
      window.removeEventListener('storage', changed);
    };
  }, []);
  function update(user) {
    setSession({ user, setup: session.setup && user?.role !== 'admin' });
    localStorage.setItem('roundlab-account', String(Date.now()));
  }
  if (problem)
    return (
      <main className="empty">
        <p>{problem}</p>
        <button className="secondary" onClick={() => location.reload()}>
          重新连接
        </button>
      </main>
    );
  if (!session)
    return (
      <main className="empty">
        <LoaderCircle className="spin" />
        正在读取账号…
      </main>
    );
  if (!session.user) return <SignIn setup={session.setup} onLogin={update} />;
  return children(session, update);
}

export function AccountMenu({ session, update }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const { user, setup } = session;
  const admin = user.role === 'admin';
  async function run(action) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  function show() {
    setOpen(true);
    setError('');
    if (admin) run(async () => setRows(await request('/auth/accounts')));
  }
  function change(row) {
    run(async () => {
      const updated = await request('/auth/accounts/' + row.id, 'PATCH', { enabled: !row.enabled });
      setRows((prev) => prev.map((r) => (r.id === row.id ? updated : r)));
    });
  }
  function activate(e) {
    e.preventDefault();
    const code = new FormData(e.currentTarget).get('setup_code');
    run(async () => {
      await request('/auth/activate', 'POST', { setup_code: code });
      window.location.replace('/');
    });
  }
  function logout() {
    run(async () => {
      await request('/auth/logout', 'POST');
      window.history.replaceState(null, '', '/');
      update(null);
    });
  }
  return (
    <>
      <button className="accountButton" onClick={show} aria-label="账号设置" title={user.username}>
        {admin ? <ShieldCheck size={18} /> : <UserRound size={18} />}
        <span>{user.username}</span>
      </button>
      {open && (
        <Dialog title={admin ? '账号管理' : '账号设置'} close={() => setOpen(false)} busy={busy}>
          <div className="row apart accountLine">
            <b>{user.username}</b>
            <span className="accent">{admin ? '管理员' : '玩家'}</span>
          </div>
          {admin && (
            <section className="accounts">
              <h3>玩家账号</h3>
              {rows
                .filter((r) => r.role === 'player')
                .map((row) => (
                  <div key={row.id} className="row apart accountLine">
                    <span>
                      {row.username}
                      <small>{row.enabled ? '正常' : '已停用'}</small>
                    </span>
                    <button className="secondary compact" disabled={busy} onClick={() => change(row)}>
                      {row.enabled ? '停用' : '恢复'}
                    </button>
                  </div>
                ))}
              {!busy && !rows.some((r) => r.role === 'player') && (
                <p className="muted">还没有普通玩家。</p>
              )}
            </section>
          )}
          {setup && !admin && (
            <form onSubmit={activate}>
              <label>
                管理员导入码
                <input name="setup_code" type="password" required autoComplete="off" />
              </label>
              <button className="secondary" disabled={busy}>
                激活管理员并导入旧数据
              </button>
            </form>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button className="secondary wide" disabled={busy} onClick={logout}>
            <LogOut size={16} />
            退出登录
          </button>
        </Dialog>
      )}
    </>
  );
}
