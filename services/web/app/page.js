'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  Ellipsis,
  CircleCheck,
  Clapperboard,
  Crosshair,
  Dumbbell,
  Film,
  Layers3,
  LoaderCircle,
  MessageSquareText,
  Minus,
  Plus,
  RotateCcw,
  Search,
  Target,
  Upload,
  X,
} from 'lucide-react';
import { apiRoot, date, request, score, statuses, time } from './api';
import { Dialog, MatchResult, UploadDialog } from './dialogs';
import Review from './review';
import ChatHome from './chat';
import { AccountGate, AccountMenu } from './account';

function go(page, id) {
  window.location.hash = id ? `${page}/${id}` : page;
}

function RecordingDialog({ item, close, saved }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    const archived =
      event.nativeEvent.submitter?.value === 'archive' ? !item.archived_at : !!item.archived_at;
    setBusy(true);
    try {
      await request('/videos/' + item.id, 'PATCH', {
        ...data,
        info_revision: item.info_revision,
        archived,
      });
      await saved(archived);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Dialog title="管理录像" close={close} busy={busy}>
      <form onSubmit={submit}>
        <label>
          录像标题
          <input name="title" defaultValue={item.title} maxLength={100} required />
        </label>
        <div className="formgrid two">
          <label>
            我方角色
            <input name="player" defaultValue={item.player} maxLength={40} required />
          </label>
          <label>
            对方角色
            <input name="opponent" defaultValue={item.opponent} maxLength={40} required />
          </label>
        </div>
        {item.source === 'upload' && <MatchResult value={item.match_result} />}
        <small>归档后可在「已归档」中恢复。训练计划仍可回看这段录像。</small>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="row apart">
          <button type="submit" value="save" disabled={busy} className="primary">
            保存修改
          </button>
          <button type="submit" value="archive" disabled={busy} className="secondary">
            {item.archived_at ? '恢复录像' : '归档录像'}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function Library({ videos, openUpload, refresh, notify }) {
  const [editing, setEditing] = useState(null);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');
  const filtered = videos.filter(
    (v) =>
      (filter === 'archive'
        ? !!v.archived_at
        : !v.archived_at && (filter === 'all' || v.source === filter)) &&
      [v.title, v.player, v.opponent].join(' ').toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <>
      <div className="sectiontitle row apart">
        <div>
          <div className="kicker">REPLAY LIBRARY</div>
          <h1>
            录像库 <small>{filtered.length}</small>
          </h1>
        </div>
        <button className="primary" onClick={() => openUpload()}>
          <Upload size={17} />
          上传录像
        </button>
      </div>
      <div className="row toolbar apart">
        <div className="row segments">
          {[
            ['all', '全部'],
            ['upload', '实战'],
            ['demo', '演示'],
            ['archive', '已归档'],
          ].map(([key, label]) => (
            <button
              className={filter === key ? 'selected' : ''}
              key={key}
              onClick={() => setFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="search">
          <Search size={16} />
          <input
            type="search"
            placeholder="搜索录像或角色"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>
      <div className="library">
        {filtered.map((v) => (
          <div className="videoRow" key={v.id}>
            <button className="videoitem" onClick={() => go('review', v.id)}>
              <div className="thumb">
                {v.status === 'done' ? (
                  <img alt="" src={`${apiRoot}/videos/${v.id}/media/poster`} />
                ) : (
                  <Film size={26} />
                )}
                {v.meta && <span>{time(v.meta.duration)}</span>}
              </div>
              <div className="itemtitle">
                <b>{v.title}</b>
                <small>
                  {v.player} <i>VS</i> {v.opponent} · {date(v.created_at)}
                </small>
              </div>
              <span className="source">
                {v.source === 'demo' ? '演示' : '实战'}
                {v.parent_task ? ' · 复测' : ''}
              </span>
              <div className="itemstat">
                <b>
                  {v.report
                    ? v.report.scored
                      ? score(v.report.score)
                      : `${v.report.total} 处`
                    : statuses[v.status]}
                </b>
                <small>
                  {v.report
                    ? v.report.scored
                      ? `决策合理率 · ${v.report.scored} 处`
                      : '待确认片段'
                    : `进度 ${v.progress}%`}
                </small>
              </div>
            </button>
            <button
              className="icon manageVideo"
              aria-label={'管理录像 ' + v.title}
              title="管理录像"
              onClick={() => setEditing(v)}
            >
              <Ellipsis size={19} />
            </button>
          </div>
        ))}
      </div>
      {editing && (
        <RecordingDialog
          item={editing}
          close={() => setEditing(null)}
          saved={async (archived) => {
            await refresh();
            setEditing(null);
            notify(
              archived === !!editing.archived_at
                ? '录像信息已更新'
                : archived
                  ? '录像已归档'
                  : '录像已恢复',
            );
          }}
        />
      )}
      {!filtered.length && (
        <div className="empty">
          <Clapperboard size={34} />
          <h2>{videos.length ? '没有符合条件的录像' : '开始第一场复盘'}</h2>
          <p>
            {videos.length
              ? '试试其他角色名或筛选条件。'
              : '上传对局，或用预标注的演示录像体验完整流程。'}
          </p>
          {!videos.length && (
            <button className="primary" onClick={() => openUpload()}>
              选择录像 <ArrowUpRight size={17} />
            </button>
          )}
        </div>
      )}
    </>
  );
}

function Trend({ task }) {
  if (!task.history?.length) return null;
  const entries = [{ id: task.recording_id, ...task.baseline }, ...task.history];
  return (
    <div className="trend">
      <div className="row apart">
        <b>复测记录</b>
        <small>点击回看对应录像</small>
      </div>
      {entries.map((point, index) => (
        <button key={point.id} onClick={() => go('review', point.id)}>
          <span>{index === 0 ? '基线' : `复测 ${index}`}</span>
          <span className="progress">
            <span style={{ width: `${point.score || 0}%` }} />
          </span>
          <small>{point.scored} 次</small>
          <b>{score(point.score)}</b>
        </button>
      ))}
    </div>
  );
}

function Tasks({ tasks, openUpload, refresh, notify }) {
  const [pending, setPending] = useState('');
  async function update(t, reps) {
    if (pending) return;
    setPending(t.id);
    try {
      await request('/tasks/' + t.id, 'PATCH', { reps, progress_revision: t.progress_revision });
      await refresh();
    } catch (e) {
      notify(e.message);
      await refresh().catch((error) => notify(error.message));
    } finally {
      setPending('');
    }
  }
  return (
    <>
      <div className="sectiontitle">
        <div className="kicker">TRAINING PLAN</div>
        <h1>
          训练计划 <small>{tasks.length}</small>
        </h1>
      </div>
      {!tasks.length && (
        <div className="empty">
          <Target size={36} />
          <h2>还没有训练任务</h2>
          <p>打开一份复盘报告，选择你要练的动作。</p>
          <button className="primary" onClick={() => go('library')}>
            进入录像库 <ArrowRight size={16} />
          </button>
        </div>
      )}
      <div className="tasks">
        {tasks.map((t) => (
          <section key={t.id} className="task">
            <div className="row apart">
              <span className={'tag ' + (t.completed_at ? 'accent' : '')}>
                {t.completed_at ? <CircleCheck size={16} /> : <Crosshair size={16} />}{' '}
                {t.completed_at ? '已练完' : '训练中'} {t.source === 'demo' ? ' · 演示' : ''}
              </span>
              <small>{date(t.created_at)}</small>
            </div>
            <h2>{t.title}</h2>
            {t.recording_id ? (
              <button className="plain origin" onClick={() => go('review', t.recording_id)}>
                {t.video_title}
                <ArrowUpRight size={14} />
              </button>
            ) : (
              <span className="plain origin">教练对话 · 自主训练</span>
            )}
            <p>{t.instruction}</p>
            <div className="row apart">
              <small>{t.recording_id ? '基线合理率 ' + score(t.baseline.score) : '练习进度'}</small>
              <b>
                {t.reps} / {t.goal} 次
              </b>
            </div>
            <div className="progress">
              <div style={{ width: `${(100 * t.reps) / t.goal}%` }} />
            </div>
            <div className="row taskbuttons">
              <button
                className="secondary compact"
                aria-label="减少一次"
                disabled={!!pending || t.reps === 0}
                onClick={() => update(t, t.reps - 1)}
              >
                <Minus size={15} />
              </button>
              <button
                className="secondary compact"
                disabled={!!pending || !!t.completed_at}
                onClick={() => update(t, t.reps + 1)}
              >
                <Plus size={15} />
                记一次
              </button>
              {!t.completed_at && (
                <button className="plain" disabled={!!pending} onClick={() => update(t, t.goal)}>
                  全部完成
                </button>
              )}
              {t.recording_id && (
                <button
                  className="primary compact push"
                  disabled={!t.baseline.scored}
                  onClick={() => openUpload(t)}
                >
                  {t.source === 'demo' ? '示例复测' : '上传复测'}
                  <ArrowRight size={15} />
                </button>
              )}
            </div>
            {t.recording_id && !t.baseline.scored && (
              <p>请回到原录像，为「{t.title}」标注至少一处决策。</p>
            )}
            <Trend task={t} />
            {t.retest_id && !t.history?.some((item) => item.id === t.retest_id) && (
              <button className="plain accent retest" onClick={() => go('review', t.retest_id)}>
                查看最近一次复测 <ArrowUpRight size={14} />
              </button>
            )}
          </section>
        ))}
      </div>
    </>
  );
}

export default function Page() {
  return (
    <AccountGate>
      {(session, update) => <Workspace key={session.user.id} session={session} update={update} />}
    </AccountGate>
  );
}

function Workspace({ session, update }) {
  const [route, setRoute] = useState('');
  const [videos, setVideos] = useState([]);
  const [video, setVideo] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [rules, setRules] = useState([]);
  const [upload, setUpload] = useState(null);
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const timer = useRef();
  const [page, id, frame] = route.split('/');
  const home = page === 'home';
  function notify(text) {
    clearTimeout(timer.current);
    setToast(text);
    timer.current = setTimeout(() => setToast(''), 3500);
  }
  function openUpload(task) {
    setUpload({ task });
  }
  function opened(key) {
    setUpload(null);
    go('review', key);
  }
  const refresh = useCallback(async () => {
    const [items, plans, types] = await Promise.all([
      request('/videos'),
      request('/tasks'),
      request('/rules'),
    ]);
    setVideos(items);
    setTasks(plans);
    setRules(types);
    return items;
  }, []);
  useEffect(() => {
    const change = () => {
      setRoute(window.location.hash.slice(1) || 'home');
      window.scrollTo(0, 0);
    };
    window.addEventListener('hashchange', change);
    change();
    return () => window.removeEventListener('hashchange', change);
  }, []);
  useEffect(() => {
    if (!route) return;
    let active = true;
    let poll;
    async function load() {
      try {
        const items = await refresh();
        if (!active) return;
        if (page === 'review' && !id) {
          const visible = items.filter((v) => !v.archived_at);
          const first = visible.find((v) => v.status === 'done' && !v.parent_task) || visible[0];
          window.location.replace(first ? `#review/${first.id}` : '#library');
          return;
        }
        const detail = page === 'review' && id ? await request('/videos/' + id) : null;
        if (!active) return;
        setVideo(detail);
        setError('');
        setLoading(false);
        if (
          (detail && ['processing', 'queued'].includes(detail.status)) ||
          (page === 'library' && items.some((v) => ['processing', 'queued'].includes(v.status)))
        )
          poll = setTimeout(load, 1800);
      } catch (e) {
        if (active) {
          setError(e.message);
          setLoading(false);
        }
      }
    }
    setLoading(true);
    setError('');
    load();
    return () => {
      active = false;
      clearTimeout(poll);
    };
  }, [route, refresh, retry]);
  const navigation = [
    ['home', 'AI 教练', MessageSquareText],
    ['review', '复盘台', Layers3],
    ['library', '录像库', Clapperboard],
    ['tasks', '训练计划', Dumbbell],
  ];
  return (
    <>
      <header>
        <div className="bar row">
          <button className="logo" onClick={() => go('home')} aria-label="Roundlab 首页">
            <span className="symbol">
              <i />
              <i />
              <i />
            </span>
            ROUND<span>LAB</span>
          </button>
          <nav>
            {navigation.map(([name, label, Icon]) => (
              <button
                key={name}
                className={name === page ? 'active' : ''}
                onClick={() => go(name, name === 'review' && page === 'review' ? id : null)}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </nav>
          <button
            className="primary compact topupload"
            onClick={() => (home ? (id ? go('home') : setRetry((n) => n + 1)) : openUpload())}
          >
            <Plus size={18} />
            {home ? '新对话' : '新建复盘'}
          </button>
          <AccountMenu session={session} update={update} />
        </div>
      </header>
      <main className={home ? 'chatPage' : ''}>
        {error ? (
          <div className="empty">
            <h2>暂时无法读取</h2>
            <p>{error}</p>
            <div className="row">
              <button className="secondary" onClick={() => go('library')}>
                录像库
              </button>
              <button className="primary" onClick={() => setRetry((v) => v + 1)}>
                重新加载
              </button>
            </div>
          </div>
        ) : loading ? (
          <div className="empty">
            <LoaderCircle className="spin" />
            正在读取复盘…
          </div>
        ) : home ? (
          <ChatHome key={route} conversationId={id} {...{ go, videos, tasks, rules, refresh, notify }} />
        ) : page === 'tasks' ? (
          <Tasks {...{ tasks, openUpload, refresh, notify }} />
        ) : page === 'review' && video?.id === id ? (
          video.status === 'done' ? (
            <Review
              key={route}
              startFrame={frame}
              {...{ video, setVideo, rules, tasks, go, refresh, notify }}
            />
          ) : (
            <div className="empty">
              {video.status !== 'failed' && <LoaderCircle className="spin" />}
              <h2>{video.title}</h2>
              <p>{video.error || `${statuses[video.status]} · ${video.progress}%`}</p>
              <div className="row">
                <button className="secondary" onClick={() => go('library')}>
                  返回录像库
                </button>
                {video.status === 'failed' && (
                  <button
                    className="primary"
                    onClick={async () => {
                      try {
                        await request(`/videos/${id}/retry`, 'POST');
                        setRetry((n) => n + 1);
                      } catch (e) {
                        notify(e.message);
                      }
                    }}
                  >
                    <RotateCcw size={16} />
                    重新解析
                  </button>
                )}
              </div>
            </div>
          )
        ) : (
          <Library {...{ videos, openUpload, refresh, notify }} />
        )}
      </main>
      {upload && <UploadDialog close={() => setUpload(null)} task={upload.task} opened={opened} />}
      {toast && (
        <div className="toast" role="status">
          {toast}
          <button className="icon" onClick={() => setToast('')}>
            <X size={15} />
          </button>
        </div>
      )}
    </>
  );
}
