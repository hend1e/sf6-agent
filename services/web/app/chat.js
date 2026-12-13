'use client';
import { useEffect, useRef, useState } from 'react';
import {
  ArrowUp,
  ArrowUpRight,
  ChevronRight,
  CircleCheck,
  Clapperboard,
  Dumbbell,
  History,
  LoaderCircle,
  MessageSquare,
  PanelLeft,
  Play,
  Repeat2,
  RotateCcw,
  Plus,
  TrendingUp,
  Upload,
  X,
} from 'lucide-react';
import { apiRoot, request, score, time, statuses } from './api';
import { Dialog, UploadDialog } from './dialogs';
import { TrainingEvidence, ToolTrace } from './review';
import './chat.css';

// The VMware LAN address can be served over HTTP, where randomUUID isn't available.
function newId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  return Array.from(
    bytes,
    (n, i) => ([4, 6, 8, 10].includes(i) ? '-' : '') + n.toString(16).padStart(2, '0'),
  ).join('');
}

function Replay({ item, onClick }) {
  return (
    <button className="chatReplay" onClick={onClick}>
      <img alt="" src={apiRoot + '/videos/' + item.id + '/media/poster'} />
      <span>
        <b>{item.title}</b>
        <small>
          {item.source === 'demo' ? '演示' : '实战'} · {time(item.meta.duration)}
        </small>
      </span>
    </button>
  );
}

function ClipPlayer({ clip, go, close }) {
  const player = useRef(null);
  const [loop, setLoop] = useState(false);
  const [problem, setProblem] = useState('');
  function replay() {
    const node = player.current;
    node.currentTime = clip.start;
    node.play().catch((err) => {
      if (err.name !== 'AbortError') setProblem('请点播放器的播放按钮继续。');
    });
  }
  useEffect(() => {
    const node = player.current;
    let handle;
    function checkBounds() {
      if (node.seeking || node.paused) return;
      if (node.currentTime < clip.start || (loop && node.currentTime >= clip.end)) {
        node.currentTime = clip.start;
      } else if (node.currentTime >= clip.end) {
        node.pause();
        node.currentTime = clip.end;
      }
    }
    function checkFrame() {
      checkBounds();
      if (!node.paused) handle = requestAnimationFrame(checkFrame);
    }
    function startChecking() {
      cancelAnimationFrame(handle);
      handle = requestAnimationFrame(checkFrame);
    }
    node.addEventListener('play', startChecking);
    node.addEventListener('timeupdate', checkBounds);
    if (!node.paused) startChecking();
    return () => {
      cancelAnimationFrame(handle);
      node.removeEventListener('play', startChecking);
      node.removeEventListener('timeupdate', checkBounds);
    };
  }, [clip, loop]);
  return (
    <section className="clipPreview">
      <video
        ref={player}
        playsInline
        muted
        controls
        preload="metadata"
        src={apiRoot + '/videos/' + clip.recording_id + '/media/play'}
        aria-label={'原录像片段 · ' + clip.title}
        onLoadedMetadata={replay}
        onEnded={() => {
          if (loop) replay();
        }}
        onPlay={(e) => {
          setProblem('');
          const node = e.currentTarget;
          if (node.currentTime >= clip.end || node.currentTime < clip.start)
            node.currentTime = clip.start;
        }}
        onError={() => setProblem('原录像加载失败，请重新打开复盘台。')}
      />
      {problem && <p className="warning">{problem}</p>}
      <div className="row clipControls">
        <small>
          {time(clip.start, true)} – {time(clip.end, true)}
        </small>
        <button className="icon" aria-label="重新播放片段" title="重新播放" onClick={replay}>
          <RotateCcw size={15} />
        </button>
        <button
          className="icon"
          aria-label="循环播放片段"
          title="循环播放"
          aria-pressed={loop}
          onClick={() => {
            setLoop(!loop);
            if (!loop && player.current.paused) replay();
          }}
        >
          <Repeat2 size={16} />
        </button>
        <select
          aria-label="片段倍速"
          className="mode"
          defaultValue="1"
          onChange={(e) => {
            player.current.playbackRate = Number(e.target.value);
          }}
        >
          {[0.25, 0.5, 1, 1.5, 2].map((n) => (
            <option key={n} value={n}>
              {n}×
            </option>
          ))}
        </select>
        <button
          className="plain accent push"
          onClick={() => go('review', clip.recording_id + '/' + clip.frame)}
        >
          定位 F {clip.frame}
          <ArrowUpRight size={14} />
        </button>
        <button className="icon" aria-label="收起片段" onClick={close}>
          <X size={16} />
        </button>
      </div>
    </section>
  );
}

function Turn({ turn, tasks, rules, videos, go, refresh, notify, choose, activeClip, setActiveClip }) {
  const { answer: a, recording_id: vid } = turn;
  const video = videos.find((v) => v.id === vid);
  const [saving, setSaving] = useState(false);
  const target =
    a.evidence?.find((e) => e.decision === 'mistake') || a.evidence?.find((e) => e.decision === 'good');
  const rule = rules.find((r) => r.id === target?.rule_id);
  const plan =
    a.plan ||
    (rule && a.kind === 'diagnosis' && { title: rule.label, instruction: rule.drill, goal: 10 });
  const saved = tasks.some((t) =>
    a.plan ? t.origin_message === turn.id : t.recording_id === vid && t.rule_id === rule?.id,
  );
  const jump = (frame) => go('review', vid + '/' + frame);
  const stale = video && video.revision !== turn.revision;
  async function add() {
    if (saved) return go('tasks');
    setSaving(true);
    try {
      if (a.plan) await request('/conversations/messages/' + turn.id + '/task', 'POST');
      else
        await request('/videos/' + vid + '/tasks', 'POST', {
          rule_id: rule.id,
          goal: 10,
          revision: turn.revision,
        });
      await refresh();
      notify('已加入训练计划');
    } catch (e) {
      notify(e.message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <article className="chatTurn">
      <div className="userLine">
        {a.title && (
          <small>
            <Clapperboard size={15} />
            {a.title}
          </small>
        )}
        {turn.question}
      </div>
      <div className="row byline">
        <span className="symbol">
          <i />
          <i />
          <i />
        </span>
        ROUNDLAB
        <small>
          {a.kind === 'preview'
            ? '画面初筛'
            : a.mode === 'rules'
              ? '数据与规则'
              : a.grounded || a.kind === 'progress'
                ? 'AI 选帧 · 规则核对'
                : 'DeepSeek Flash 教练'}
          {a.rounds ? ' · ' + a.rounds + ' 轮 · ' + (a.elapsed_ms / 1000).toFixed(1) + ' 秒' : ''}
        </small>
      </div>
      {a.fallback_reason && <small className="warning">{a.fallback_reason}</small>}
      <p className="replyText">{a.answer}</p>
      {a.report && (
        <div className="reportBox">
          <button className="row apart" onClick={() => go('review', vid)}>
            <b>
              {a.source === 'demo' ? '演示复盘' : '复盘报告'} · {a.title}
            </b>
            <ArrowUpRight size={17} />
          </button>
          {a.report.scored > 0 && (
            <div className="row reportNumbers">
              <div>
                <b>{score(a.report.score)}</b>
                <small>决策合理率</small>
              </div>
              <div>
                <b>
                  {a.report.scored} / {a.report.total}
                </b>
                <small>已标注决策</small>
              </div>
              <div>
                <b>{a.report.mistakes}</b>
                <small>可改进</small>
              </div>
            </div>
          )}
          {stale && (
            <p className="warning">标记已更新。这份报告保留了提问时的统计，重新发送可查看新结果。</p>
          )}
          {a.kind !== 'preview' && a.report.summary !== a.answer && <p>{a.report.summary}</p>}
          {!a.clips?.length && (
            <div className="row chips">
              {a.evidence.map((e, i) => (
                <button key={i} className="chip" onClick={() => jump(e.frame)}>
                  <Play size={12} />F {e.frame} · {rules.find((r) => r.id === e.rule_id)?.label}
                </button>
              ))}
            </div>
          )}
          <button className="plain accent" onClick={() => go('review', vid)}>
            打开复盘台{!a.report.scored ? '标注决策' : ''} <ChevronRight size={14} />
          </button>
        </div>
      )}
      {!!a.clips?.length && (
        <div className="clipList">
          {a.clips.map((clip, i) => {
            const key = turn.id + '-' + i;
            const opened = activeClip === key;
            const changed =
              !vid && videos.find((v) => v.id === clip.recording_id)?.revision !== clip.revision;
            return (
              <div key={key}>
                <button
                  className="clipEntry"
                  aria-expanded={opened}
                  onClick={() => setActiveClip(opened ? null : key)}
                >
                  <Play size={14} fill="currentColor" />
                  <span>{time(clip.at, true)}</span>
                  <span>
                    {clip.label}
                    {!vid && (
                      <small>
                        {clip.title}
                        {changed ? ' · 标记已更新' : ''}
                      </small>
                    )}
                  </span>
                  <span>{opened ? '收起' : '播放原片'}</span>
                </button>
                {opened && <ClipPlayer clip={clip} go={go} close={() => setActiveClip(null)} />}
              </div>
            );
          })}
        </div>
      )}
      {a.recordings?.map((v) => (
        <button key={v.id} className="historyResult row apart" onClick={() => choose(v.id)}>
          <span>
            {v.source} · {v.title} {{ win: ' · 胜', loss: ' · 负', draw: ' · 平' }[v.match_result]}
          </span>
          <b>
            {score(v.score)} <ChevronRight size={14} />
          </b>
        </button>
      ))}
      {a.show_tasks && (
        <button className="plain accent" onClick={() => go('tasks')}>
          查看训练计划 <ChevronRight size={15} />
        </button>
      )}
      <TrainingEvidence plans={a.training} go={go} video={{ id: vid }} />
      {plan && !stale && (
        <div className="reportBox">
          <div className="row apart">
            <b>
              {plan.title} · {plan.goal} 次
            </b>
            <button disabled={saving} className="plain accent" onClick={add}>
              {saved ? <CircleCheck size={15} /> : <Plus size={15} />}
              {saved ? '查看训练计划' : '加入训练计划'}
            </button>
          </div>
          <p>{plan.instruction}</p>
        </div>
      )}
      {video && <ToolTrace answer={a} rules={rules} video={video} seek={jump} />}
    </article>
  );
}

export default function ChatHome({ conversationId, go, videos, rules, tasks, refresh, notify }) {
  const [cid] = useState(() => conversationId || newId());
  const [sessions, setSessions] = useState([]);
  const [turns, setTurns] = useState([]);
  const [draft, setDraft] = useState('');
  const [attachment, setAttachment] = useState(null);
  const [dialog, setDialog] = useState('');
  const [drawer, setDrawer] = useState(false);
  const [loading, setLoading] = useState(!!conversationId);
  const [pending, setPending] = useState(null);
  const [activeClip, setActiveClip] = useState(null);
  const [error, setError] = useState('');
  const [failed, setFailed] = useState(null);
  const input = useRef(null);
  const log = useRef(null);
  const active = useRef(true);
  const recent = videos.filter((v) => v.status === 'done' && !v.archived_at);
  const empty = !turns.length && !pending;
  const busy = loading || !!pending;
  useEffect(() => {
    active.current = true;
    let canceled = false;
    async function load() {
      try {
        const [list, history] = await Promise.all([
          request('/conversations'),
          conversationId ? request('/conversations/' + cid) : [],
        ]);
        if (canceled) return;
        setSessions(list);
        if (conversationId) {
          setTurns(history);
          const last = history.at(-1);
          if (last?.recording_id) setAttachment({ id: last.recording_id, title: last.answer.title });
        }
      } catch (e) {
        if (!canceled) setError(e.message);
      } finally {
        if (!canceled) setLoading(false);
      }
    }
    load();
    return () => {
      active.current = false;
      canceled = true;
    };
  }, [cid, conversationId]);
  useEffect(() => {
    const area = log.current;
    if (area) {
      const latest = area.querySelector('.chatTurn:last-child');
      area.scrollTop = latest ? latest.offsetTop - area.offsetTop : area.scrollHeight;
    }
  }, [turns, pending]);
  function choose(id) {
    if (busy) return;
    const item = videos.find((v) => v.id === id);
    setAttachment(item);
    setDialog('');
    setDrawer(false);
    input.current?.focus();
  }
  async function send(question, video = attachment) {
    const text = question.trim() || (video ? '帮我复盘这局，找出最需要练习的地方。' : '');
    if (!text || busy) return;
    setError('');
    setFailed(null);
    setActiveClip(null);
    setDraft('');
    setDrawer(false);
    setPending({ text, status: video ? '正在读取录像…' : '教练正在思考…' });
    try {
      if (video) {
        let info = await request('/videos/' + video.id);
        while (active.current && ['queued', 'processing'].includes(info.status)) {
          setPending({ text, status: statuses[info.status] + ' · ' + info.progress + '%' });
          await new Promise((resolve) => setTimeout(resolve, 1500));
          if (!active.current) return;
          info = await request('/videos/' + video.id);
        }
        if (!active.current) return;
        if (info.status === 'failed') {
          setFailed(info.id);
          throw new Error(info.error || '录像解析失败');
        }
        setAttachment(info);
        setPending({ text, status: '正在核对片段和决策…' });
        await refresh();
      }
      const turn = await request('/conversations/messages', 'POST', {
        conversation_id: cid,
        position: turns.length + 1,
        question: text,
        recording_id: video?.id || null,
      });
      if (!active.current) return;
      if (!conversationId) go('home', cid);
      else {
        if (!turn.recording_id) setAttachment(null);
        setTurns((prev) => [...prev, turn]);
        setSessions((prev) => [
          ...prev.filter((s) => s.id === cid),
          ...prev.filter((s) => s.id !== cid),
        ]);
      }
    } catch (e) {
      if (active.current) {
        setDraft(text);
        setError(e.message);
      }
    } finally {
      if (active.current) setPending(null);
    }
  }
  const suggestions = [
    [Play, '今日复盘', '我今天有哪些问题？'],
    [Dumbbell, '制定训练计划', '我刚入门，帮我制定一份对空训练计划。'],
    [TrendingUp, '查询历史战绩', '看看我最近的战绩和决策合理率。'],
    [History, '查看训练进度', '我的训练进度怎么样？'],
  ];
  return (
    <div className="chatShell">
      {drawer && (
        <button className="drawerShade" aria-label="关闭侧栏" onClick={() => setDrawer(false)} />
      )}
      <aside className={'chatRail' + (drawer ? ' opened' : '')}>
        <div className="row apart">
          <h3>历史对话</h3>
          <button className="icon drawerToggle" aria-label="收起历史" onClick={() => setDrawer(false)}>
            <X size={16} />
          </button>
        </div>
        <div className="sessionList">
          {!sessions.length && <small>发出第一条消息后，对话会保存在这里。</small>}
          {sessions.map((s) => (
            <button
              key={s.id}
              className={s.id === cid ? 'current' : ''}
              onClick={() => {
                setDrawer(false);
                go('home', s.id);
              }}
            >
              <MessageSquare size={15} />
              <span>{s.title}</span>
            </button>
          ))}
        </div>
        <div className="railReplays">
          <div className="row apart">
            <h3>最近录像</h3>
            <button className="plain" onClick={() => go('library')}>
              全部 <ChevronRight size={12} />
            </button>
          </div>
          {recent.slice(0, 3).map((item) => (
            <Replay key={item.id} item={item} onClick={() => choose(item.id)} />
          ))}
          {!recent.length && <small>上传对局录像后即可复盘。</small>}
        </div>
      </aside>
      <section className={'chatArea' + (empty ? ' welcome' : '')}>
        <button className="drawerToggle plain" onClick={() => setDrawer(true)}>
          <PanelLeft size={16} /> 历史对话
        </button>
        {loading ? (
          <div className="empty">
            <LoaderCircle className="spin" />
          </div>
        ) : empty ? (
          <div className="invitation">
            <div className="coachEmblem">
              <span className="symbol">
                <i />
                <i />
                <i />
              </span>
            </div>
            <h1>
              今天想练什么<span>？</span>
            </h1>
            <p>聊聊街霸 6 的对局思路，或上传一段录像一起复盘。</p>
          </div>
        ) : (
          <div className="chatLog" role="log" ref={log}>
            <div className="chatWidth">
              {turns.map((turn) => (
                <Turn
                  key={turn.id}
                  {...{
                    turn,
                    tasks,
                    rules,
                    videos,
                    go,
                    refresh,
                    notify,
                    choose,
                    activeClip,
                    setActiveClip,
                  }}
                />
              ))}
              {pending && (
                <div className="chatTurn">
                  <div className="userLine">{pending.text}</div>
                  <div className="row muted" role="status">
                    <LoaderCircle className="spin" size={17} />
                    {pending.status}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
        <div className="chatWidth chatFoot">
          {error && (
            <p role="alert" className="error">
              {error}{' '}
              {failed && (
                <button className="plain" onClick={() => go('review', failed)}>
                  查看解析详情
                </button>
              )}
            </p>
          )}
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              send(draft);
            }}
          >
            {attachment && (
              <div className="attached row">
                <Clapperboard size={15} />
                <span>{attachment.title}</span>
                <button
                  type="button"
                  className="icon"
                  aria-label="移除录像"
                  disabled={busy}
                  onClick={() => {
                    setAttachment(null);
                    setFailed(null);
                    setError('');
                  }}
                >
                  <X size={15} />
                </button>
              </div>
            )}
            <textarea
              ref={input}
              aria-label="给教练发消息"
              rows={2}
              maxLength={500}
              disabled={busy}
              placeholder={
                attachment ? '问问这局的细节，或直接发送开始复盘…' : '问教练，或者说说你遇到的问题…'
              }
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === 'Enter' &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing &&
                  e.keyCode !== 229
                ) {
                  e.preventDefault();
                  send(draft);
                }
              }}
            />
            <div className="row">
              <button
                className="attachBtn"
                type="button"
                disabled={busy}
                onClick={() => setDialog('upload')}
              >
                <Upload size={16} />
                上传录像
              </button>
              <button
                className="attachBtn"
                type="button"
                disabled={busy}
                onClick={() => setDialog('choose')}
              >
                <Clapperboard size={16} />
                从录像库选
              </button>
              <button
                className="sendBtn push"
                aria-label="发送消息"
                disabled={busy || (!draft.trim() && !attachment)}
              >
                {busy ? (
                  <LoaderCircle size={19} className="spin" />
                ) : (
                  <ArrowUp size={21} strokeWidth={2.5} />
                )}
              </button>
            </div>
          </form>
          {empty && !loading && !attachment && (
            <div className="suggested">
              {suggestions.map(([Icon, label, q]) => (
                <button key={label} onClick={() => send(q, null)}>
                  <Icon size={16} />
                  {label}
                </button>
              ))}
            </div>
          )}
        </div>
      </section>
      {dialog === 'upload' && (
        <UploadDialog
          close={() => setDialog('')}
          opened={(id) => {
            setDialog('');
            const video = { id, title: '新上传的录像' };
            setAttachment(video);
            send(draft, video);
          }}
        />
      )}
      {dialog === 'choose' && (
        <Dialog title="选择一段录像" close={() => setDialog('')}>
          <div className="chatChoices">
            {recent.map((item) => (
              <Replay key={item.id} item={item} onClick={() => choose(item.id)} />
            ))}
            {!recent.length && <p className="muted">还没有解析完成的录像。</p>}
            <button className="secondary compact" onClick={() => setDialog('upload')}>
              <Upload size={15} />
              上传新录像
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
