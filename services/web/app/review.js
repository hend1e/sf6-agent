'use client';
import { useEffect, useRef, useState } from 'react';
import {
  ArrowRight,
  ArrowUp,
  Bot,
  ChevronLeft,
  CircleCheck,
  Download,
  Expand,
  Flag,
  History,
  ListFilter,
  Repeat2,
  MessageCircle,
  Reply,
  Pause,
  Pencil,
  Play,
  Plus,
  ScanLine,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
  Zap,
} from 'lucide-react';
import { apiRoot, date, labels, request, score, time } from './api';
import { MarkDialog, VersionsDialog } from './dialogs';

function Player({ video, player, second, setSecond, seek, mark, selected, clip, setClip }) {
  const [playing, setPlaying] = useState(false);
  const [mute, setMute] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [problem, setProblem] = useState('');
  const { duration, fps, frames } = video.meta;
  const stage = useRef(null);
  useEffect(() => {
    if (!clip) return;
    const node = player.current;
    const start = Math.max(0, clip.frame / fps - 1.5);
    const end = Math.min(duration, clip.frame / fps + 1);
    const replay = () => {
      node.currentTime = start;
      node.play().catch((error) => {
        if (error.name !== 'AbortError') setProblem('片段播放失败，请重新选择。');
      });
    };
    const checkEnd = () => {
      if (!node.paused && node.currentTime >= end) node.currentTime = start;
    };
    node.addEventListener('timeupdate', checkEnd);
    node.addEventListener('ended', replay);
    replay();
    return () => {
      node.removeEventListener('timeupdate', checkEnd);
      node.removeEventListener('ended', replay);
    };
  }, [clip, player, duration, fps]);
  const frame = Math.min(frames - 1, Math.floor(second * fps + 0.0001));
  useEffect(() => {
    const node = player.current;
    if (!node.requestVideoFrameCallback || !playing) return;
    let handle;
    function presented(_, metadata) {
      if (!node.paused && !node.seeking) setSecond(metadata.mediaTime);
      handle = node.requestVideoFrameCallback(presented);
    }
    handle = node.requestVideoFrameCallback(presented);
    return () => node.cancelVideoFrameCallback(handle);
  }, [playing, player, setSecond]);
  function toggle() {
    if (player.current.paused)
      player.current.play().catch(() => setProblem('当前浏览器无法播放此录像，请换用 H.264 格式。'));
    else player.current.pause();
  }
  function move(delta) {
    seek(Math.max(0, Math.min(frames - 1, frame + delta)));
  }
  useEffect(() => {
    function key(e) {
      if (
        document.querySelector('dialog[open]') ||
        e.target.closest('input,select,textarea,[contenteditable]') ||
        (e.key === ' ' && e.target.closest('button'))
      )
        return;
      if (e.key === ' ') {
        e.preventDefault();
        toggle();
      }
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        move(-1);
      }
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        move(1);
      }
    }
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  });
  return (
    <section className="player" ref={stage}>
      <div className="screen">
        <video
          ref={player}
          src={`${apiRoot}/videos/${video.id}/media/play`}
          playsInline
          preload="auto"
          muted={mute}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onTimeUpdate={(e) => {
            const node = e.currentTarget;
            if (!node.requestVideoFrameCallback || node.paused) setSecond(node.currentTime);
          }}
          onError={() => setProblem('视频加载失败，请刷新后重试。')}
          onClick={toggle}
        />
        {problem && <span className="videoerror">{problem}</span>}
        <div className="overlay">
          <span className="framecode">F {String(frame).padStart(5, '0')}</span>
          {clip && <span className="framecode">循环回看 · F {clip.frame}</span>}
          {video.source === 'demo' && <span className="framecode">演示录像</span>}
        </div>
      </div>
      <div className="transport">
        <div className="seek">
          <div className="track">
            <div style={{ width: `${(second / duration) * 100}%` }} />
          </div>
          <input
            type="range"
            min={0}
            max={frames - 1}
            step="1"
            value={frame}
            aria-label="录像进度"
            onChange={(e) => seek(Number(e.target.value))}
          />
          {video.events.map((e, i) => (
            <button
              key={i}
              className={`tick ${e.decision} ${selected === i ? 'current' : ''}`}
              style={{ left: `${(e.frame / frames) * 100}%` }}
              title={`第 ${e.frame} 帧`}
              aria-label={`跳转到第 ${e.frame} 帧`}
              onClick={() => seek(e.frame, i)}
            />
          ))}
        </div>
        <div className="row controls">
          <button className="icon" aria-label="上一帧" title="上一帧 ←" onClick={() => move(-1)}>
            <SkipBack size={16} />
          </button>
          <button className="icon play" aria-label={playing ? '暂停' : '播放'} onClick={toggle}>
            {playing ? <Pause fill="currentColor" size={18} /> : <Play fill="currentColor" size={18} />}
          </button>
          <button className="icon" aria-label="下一帧" title="下一帧 →" onClick={() => move(1)}>
            <SkipForward size={16} />
          </button>
          <span className="timecode">
            {time(second, true)} <span>/ {time(duration)}</span>
          </span>
          <button
            className="plain mark push"
            aria-label="标记当前帧"
            onClick={() => {
              player.current.pause();
              setClip(null);
              const at = Math.min(frames - 1, Math.floor(player.current.currentTime * fps + 0.0001));
              setSecond(at / fps);
              mark({ frame: at, rule_id: video.comparison?.rule_id });
            }}
          >
            <Flag size={15} /> <span>标记当前帧</span>
          </button>
          <select
            className="speed"
            aria-label="倍速"
            value={speed}
            onChange={(e) => {
              setSpeed(Number(e.target.value));
              player.current.playbackRate = Number(e.target.value);
            }}
          >
            {[0.25, 0.5, 0.75, 1, 1.5, 2].map((x) => (
              <option key={x} value={x}>
                {x}×
              </option>
            ))}
          </select>
          <button
            className="icon"
            aria-label={mute ? '取消静音' : '静音'}
            onClick={() => setMute(!mute)}
          >
            {mute ? <VolumeX size={17} /> : <Volume2 size={17} />}
          </button>
          <button
            className="icon"
            aria-label="全屏"
            onClick={() =>
              document.fullscreenElement ? document.exitFullscreen() : stage.current.requestFullscreen()
            }
          >
            <Expand size={16} />
          </button>
        </div>
      </div>
    </section>
  );
}

export function TrainingEvidence({ plans, go, video }) {
  if (!plans?.length) return null;
  return plans.map((plan) => (
    <div className="trainingEvidence" key={plan.original + plan.rule_id}>
      <div className="row apart">
        <b>{plan.label}</b>
        <small>
          打卡 {plan.reps} / {plan.goal}
        </small>
      </div>
      <div className="row apart">
        <button
          className="plain"
          disabled={video.id === plan.original}
          onClick={() => go('review', plan.original)}
        >
          基线 {score(plan.before)} · {plan.before_count} 次
        </button>
        <ArrowRight size={13} />
        {plan.retest ? (
          <button
            className="plain"
            disabled={video.id === plan.retest}
            onClick={() => go('review', plan.retest)}
          >
            复测 {score(plan.after)} · {plan.after_count} 次
          </button>
        ) : (
          <button className="plain accent" onClick={() => go('tasks')}>
            去复测
          </button>
        )}
      </div>
      {plan.delta != null && (
        <small>
          决策合理率 {plan.delta > 0 ? '+' : ''}
          {plan.delta} 个百分点
        </small>
      )}
    </div>
  ));
}

function CoachAction({ answer, video, tasks, train, go }) {
  if (answer.kind === 'simulation' || answer.kind === 'clarification') return null;
  if (answer.training?.length)
    return (
      <button className="plain accent coachAction" onClick={() => go('tasks')}>
        查看训练计划 <ArrowRight size={14} />
      </button>
    );
  const focus =
    answer.evidence.find((e) => e.decision === 'mistake') ||
    answer.evidence.find((e) => e.decision === 'good');
  if (!focus) return null;
  const group = video.report.groups.find((g) => g.rule_id === focus.rule_id);
  if (!group?.scored) return null;
  const added = tasks.some((t) => t.recording_id === video.id && t.rule_id === focus.rule_id);
  return (
    <button
      className="plain accent coachAction"
      onClick={() => (added ? go('tasks') : train(group.rule_id))}
    >
      {added ? <CircleCheck size={14} /> : <Plus size={14} />}
      {added ? '查看训练计划' : `加入训练 · ${group.label}`}
    </button>
  );
}

export function ToolTrace({ answer, rules, video, seek }) {
  if (!answer.trace?.length) return null;
  const labelsById = Object.fromEntries(rules.map((r) => [r.id, r.label]));
  const names = {
    select_highlights: '筛选画面变化',
    calculate_ev: '按已保存权重计算 EV',
    training_progress: '查询训练与复测',
    summarize_rules: '统计决策',
    inspect_events: '核对片段',
    Report: '提交报告',
  };
  return (
    <details className="trace">
      <summary>查看分析步骤</summary>
      {answer.total_tokens > 0 && <small>累计用量 {answer.total_tokens.toLocaleString()} tokens</small>}
      {answer.trace.map(({ tool, args, result }, i) => (
        <div className="step" key={i}>
          <div className="row apart">
            <b>
              {i + 1} · {names[tool] || tool}
            </b>
            <code>{tool}</code>
          </div>
          {result?.error && <span className="warning">{result.error}</span>}
          {tool === 'select_highlights' &&
            result.map((e) => (
              <button key={e.frame} className="traceFrame row apart" onClick={() => seek(e.frame)}>
                <span>{e.label}</span>
                <span>F {e.frame}</span>
              </button>
            ))}
          {tool === 'summarize_rules' &&
            Array.isArray(result) &&
            result.map((g) => (
              <div key={g.rule_id} className="row apart">
                <span>{labelsById[g.rule_id] || g.rule_id}</span>
                <span>
                  {g.mistakes} / {g.total} 可改进
                </span>
              </div>
            ))}
          {tool === 'inspect_events' && Array.isArray(result) && (
            <>
              {!result.length && (
                <span>{labelsById[args?.rule_id] || args?.rule_id} · 没有匹配片段</span>
              )}
              {result.map((e) => (
                <button
                  key={e.rule_id + '-' + e.frame}
                  className="traceFrame row apart"
                  onClick={() =>
                    seek(
                      e.frame,
                      video.events?.findIndex(
                        (item) => item.frame === e.frame && item.rule_id === e.rule_id,
                      ),
                    )
                  }
                >
                  <span>
                    {labelsById[e.rule_id] || e.rule_id} · F {e.frame}
                  </span>
                  <span>
                    {labels[e.decision]} / 结果{labels[e.outcome]}
                  </span>
                </button>
              ))}
            </>
          )}
          {tool === 'training_progress' &&
            Array.isArray(result) &&
            result.map((t, j) => (
              <div key={j} className="row apart">
                <span>
                  {t.label} · {t.reps}/{t.goal} 次
                </span>
                <span>
                  {score(t.before)} → {score(t.after)}
                </span>
              </div>
            ))}
          {tool === 'calculate_ev' && result?.ranking && (
            <span>
              F {args.frame} · 与最高值相差 {result.gap} HP
            </span>
          )}
          {tool === 'Report' && result?.accepted && <span>已核对 {answer.evidence.length} 处引用</span>}
        </div>
      ))}
    </details>
  );
}

function Coach({ video, seek, rules, selected, train, tasks, go }) {
  const [turns, setTurns] = useState([]);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [quick, setQuick] = useState(false);
  const [reply, setReply] = useState(null);
  const input = useRef(null);
  const box = useRef(null);
  const path = `/videos/${video.id}/chat`;
  useEffect(() => {
    let active = true;
    request(path)
      .then((rows) => {
        if (active) setTurns(rows);
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, [path, video.revision]);
  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [turns, busy]);
  const current = video.events[selected];
  async function ask(text, focus, quoted = null) {
    if (!text.trim() || busy) return;
    setBusy(true);
    setError('');
    setQuestion(text);
    try {
      const turn = await request(path, 'POST', {
        question: text,
        quick,
        revision: video.revision,
        reply_to: quoted?.id || null,
        focus: focus ? { frame: focus.frame, rule_id: focus.rule_id } : null,
      });
      setTurns((prev) => [...prev, turn]);
      setReply(null);
      setQuestion('');
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="coach">
      <div className="row apart">
        <div className="row">
          <Bot size={18} />
          <b>复盘教练</b>
        </div>
        <select
          aria-label="教练模式"
          className="mode"
          value={quick ? 'rules' : 'auto'}
          onChange={(e) => setQuick(e.target.value === 'rules')}
        >
          <option value="auto">自动 · DeepSeek Flash</option>
          <option value="rules">快速 · 规则</option>
        </select>
      </div>
      <div className="thread" ref={box}>
        {!turns.length && !busy && (
          <>
            <h3>想从哪一帧聊起？</h3>
            <p className="muted">结合这局的事件和决策标记提问。点击回答里的时间点，可以回看对应片段。</p>
          </>
        )}
        {turns.map(({ id, question: q, answer: a }) => (
          <div key={id} className="turn">
            {a.quoted_question && <small className="quote">追问 · {a.quoted_question}</small>}
            <div className="bubble">{q}</div>
            <small>
              {a.kind === 'preview'
                ? '画面初筛'
                : a.mode === 'rules'
                  ? '规则分析'
                  : a.kind === 'progress' || a.grounded
                    ? 'AI 选帧 · 规则核对'
                    : 'DeepSeek Flash 教练'}
              {a.rounds ? ` · ${a.rounds} 轮 · ${(a.elapsed_ms / 1000).toFixed(1)} 秒` : ''}
            </small>
            {a.fallback_reason && <small className="warning">{a.fallback_reason}，已用规则分析。</small>}
            <p>{a.answer}</p>
            {a.weights && (
              <small>动作权重 · {a.weights.map((w) => w.action + ' ' + w.weight).join(' / ')}</small>
            )}
            <TrainingEvidence plans={a.training} go={go} video={video} />
            <div className="row chips">
              {a.evidence.map((e, i) => (
                <button
                  className="chip"
                  key={i}
                  onClick={() =>
                    seek(
                      e.frame,
                      video.events.findIndex(
                        (item) => item.frame === e.frame && item.rule_id === e.rule_id,
                      ),
                    )
                  }
                >
                  <Play size={11} />
                  {time(e.frame / video.meta.fps, true)} · {rules.find((x) => x.id === e.rule_id)?.label}
                </button>
              ))}
            </div>
            {a.drill && <p className="muted">{a.drill}</p>}
            <CoachAction answer={a} video={video} tasks={tasks} train={train} go={go} />
            {!!a.evidence.length && (
              <button
                className="plain replyButton"
                disabled={busy}
                onClick={() => {
                  setReply({ id, question: q });
                  input.current?.focus();
                }}
              >
                <Reply size={14} />
                追问这条
              </button>
            )}
            <ToolTrace answer={a} rules={rules} video={video} seek={seek} />
          </div>
        ))}
        {busy && (
          <>
            <div className="bubble">{question}</div>
            <span className="muted">正在核对事件和证据帧…</span>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="row chips">
        {current && (
          <button
            className="chip accent"
            disabled={busy}
            onClick={() => ask('这个选择该怎么调整？', current)}
          >
            分析选中帧 · F {current.frame}
          </button>
        )}
        {current?.simulation && (
          <button
            className="chip"
            disabled={busy}
            onClick={() => ask('解释这次情景试算的收益差', current)}
          >
            解释这次试算
          </button>
        )}
        {(video.parent_task || tasks.some((t) => t.recording_id === video.id)) && (
          <button className="chip" disabled={busy} onClick={() => ask('复测有进步吗？')}>
            复测有进步吗？
          </button>
        )}
        {['我最该练什么？', '哪些判断合理但结果不利？'].map((q) => (
          <button key={q} className="chip" disabled={busy} onClick={() => ask(q)}>
            {q}
          </button>
        ))}
      </div>
      {reply && (
        <div className="row apart quote">
          <span>追问 · {reply.question}</span>
          <button aria-label="取消引用" className="plain" disabled={busy} onClick={() => setReply(null)}>
            取消
          </button>
        </div>
      )}
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          ask(question, null, reply);
        }}
      >
        <input
          ref={input}
          aria-label="向教练提问"
          placeholder="问问这局的细节…"
          value={question}
          maxLength={500}
          disabled={busy}
          onChange={(e) => setQuestion(e.target.value)}
        />
        <button aria-label="发送问题" disabled={!question.trim() || busy} className="icon">
          <ArrowUp size={18} />
        </button>
      </form>
    </section>
  );
}

function Diagnosis({ video, seek, train, tasks, go, editEvent }) {
  const { report, comparison: c } = video;
  return (
    <div className="diagnosis">
      {c && (
        <section className="comparison">
          <div className="row apart">
            <b>{c.label} · 复测</b>
            <button className="plain" onClick={() => go('review', c.original)}>
              原录像 <ArrowRight size={14} />
            </button>
          </div>
          <div className="row numbers">
            {score(c.before.score)} <ArrowRight size={20} /> {score(c.after.score)}{' '}
            <em>{c.delta == null ? '待标注' : `${c.delta > 0 ? '+' : ''}${c.delta} 个百分点`}</em>
          </div>
          <p>
            训练前 {c.before.scored} 次 · 本次 {c.after.scored} 次已标注决策
          </p>
          {!c.after.scored && <p>请在下方片段中标注「{c.label}」，或播放到对应位置后添加标记。</p>}
        </section>
      )}
      {report.scored > 0 && (
        <div className="row statline">
          {[
            [score(report.score), '决策合理率'],
            [report.scored, '已判断'],
            [report.mistakes, '可改进'],
          ].map(([n, l]) => (
            <div key={l}>
              <strong>{n}</strong>
              <small>{l}</small>
            </div>
          ))}
        </div>
      )}
      <div className="summary">
        <div className="row">
          <Zap size={17} fill="currentColor" />
          <b>{report.scored ? '本局重点' : '画面初筛'}</b>
        </div>
        <p>{report.summary}</p>
        {!!report.highlights?.length && (
          <div className="reviewHighlights">
            {report.highlights.map((e) => (
              <button
                key={e.frame}
                className="row apart"
                onClick={() =>
                  seek(
                    e.frame,
                    video.events.findIndex((v) => v.frame === e.frame && v.rule_id === e.rule_id),
                  )
                }
              >
                <span>
                  <Play size={12} /> {time(e.frame / video.meta.fps, true)}
                </span>
                {e.label}
              </button>
            ))}
          </div>
        )}
        {!!report.total && report.scored < report.total && (
          <button
            className="plain accent"
            onClick={() => editEvent(video.events.find((e) => e.decision === 'unknown'))}
          >
            <Pencil size={14} /> 标注下一处 · 剩余 {report.total - report.scored} 处
          </button>
        )}
      </div>
      {!!report.total && (
        <div className="row apart">
          <h3>{report.scored ? '训练建议' : '回看建议'}</h3>
          <small>{report.scored ? '按可改进次数排序' : '待确认片段'}</small>
        </div>
      )}
      {report.groups.map((g, i) => {
        const task = tasks.find((t) => t.recording_id === video.id && t.rule_id === g.rule_id);
        return (
          <details className="suggestion" key={g.rule_id} open={i === 0}>
            <summary>
              <span>{g.label}</span>
              <small>{g.scored ? `${g.mistakes} / ${g.scored} 可改进` : `${g.total} 处待看`}</small>
            </summary>
            <p>{g.drill}</p>
            <div className="row apart">
              <button
                className="plain"
                onClick={() =>
                  seek(
                    g.frame,
                    video.events.findIndex((e) => e.rule_id === g.rule_id && e.frame === g.frame),
                  )
                }
              >
                <Play size={13} />
                {time(g.frame / video.meta.fps, true)}
              </button>
              {!g.scored ? (
                <button className="secondary compact" onClick={() => editEvent(g)}>
                  <Pencil size={15} />
                  标注决策
                </button>
              ) : task ? (
                <button className="plain accent" onClick={() => go('tasks')}>
                  <CircleCheck size={15} />
                  已加入训练
                </button>
              ) : (
                <button className="secondary compact" onClick={() => train(g.rule_id)}>
                  <Plus size={15} />
                  加入训练
                </button>
              )}
            </div>
          </details>
        );
      })}
    </div>
  );
}

export default function Review({ video, setVideo, rules, tasks, go, refresh, notify, startFrame }) {
  const player = useRef(null);
  const [second, setSecond] = useState(0);
  const [selected, setSelected] = useState(-1);
  const [clip, setClip] = useState(null);
  const [mark, setMark] = useState(null);
  const [showVersions, setShowVersions] = useState(false);
  const [filter, setFilter] = useState('all');
  const [tab, setTab] = useState('report');
  const [coachOpened, setCoachOpened] = useState(false);
  const { events, meta } = video;
  useEffect(() => {
    const frame = Number(startFrame);
    if (!Number.isInteger(frame) || frame < 0 || frame >= meta.frames) return;
    const node = player.current;
    const locate = () => seek(frame);
    if (node.readyState >= 1) locate();
    else node.addEventListener('loadedmetadata', locate, { once: true });
    return () => node.removeEventListener('loadedmetadata', locate);
  }, [startFrame]);
  function seek(frame, index) {
    if (!player.current) return;
    setClip(null);
    player.current.pause();
    // A timestamp exactly on a frame boundary can decode the preceding frame.
    const value = Math.min((frame + 0.05) / meta.fps, meta.duration - 0.0001);
    player.current.currentTime = value;
    if (index != null && !document.querySelector('dialog[open]')) {
      const rect = player.current.getBoundingClientRect();
      if (rect.bottom < 100 || rect.top < -80)
        player.current.closest('.player').scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    setSecond(value);
    setSelected(index ?? events.findIndex((e) => e.frame === frame));
  }
  function editEvent(group) {
    const index = events.findIndex((e) => e.frame === group.frame && e.rule_id === group.rule_id);
    seek(group.frame, index);
    setMark({ ...events[index], index });
  }
  async function train(rule_id) {
    try {
      await request(`/videos/${video.id}/tasks`, 'POST', { rule_id, goal: 10 });
      await refresh();
      notify('已加入训练计划，目标 10 次');
    } catch (e) {
      notify(e.message);
    }
  }
  async function exportReport() {
    let snapshot;
    try {
      snapshot = await request('/videos/' + video.id + '/export?revision=' + video.revision);
    } catch (e) {
      notify(e.message);
      return;
    }
    const content = new Blob([JSON.stringify(snapshot, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(content);
    a.download = `roundlab-${video.id}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const visible = events
    .map((e, index) => ({ ...e, index }))
    .filter((e) => filter === 'all' || filter === e.decision);
  return (
    <>
      <div className="reviewhead row apart">
        <div>
          <button className="crumb" onClick={() => go('library')}>
            <ChevronLeft size={14} />
            录像库
          </button>
          <h1>{video.title}</h1>
          <div className="meta row">
            <b>{video.player}</b>
            <i>VS</i>
            <b>{video.opponent}</b>
            <span>·</span>
            {video.side}
            <span>·</span>
            {meta.fps} FPS<span>·</span>
            {date(video.created_at)}
          </div>
        </div>
        <button className="secondary" aria-label="导出报告" onClick={exportReport}>
          <Download size={16} />
          <span>导出报告</span>
        </button>
      </div>
      <div className="workspace">
        <div className="maincol">
          <Player
            {...{ video, player, second, setSecond, seek, mark: setMark, selected, clip, setClip }}
          />
          {clip && (
            <div className="clipbar row apart">
              <span>循环回看第 {clip.frame} 帧前后</span>
              <button className="plain accent" onClick={() => seek(clip.frame, selected)}>
                停止并定位
              </button>
            </div>
          )}
          <div className="row apart sectionhead">
            <h2>
              关键片段 <small>{visible.length}</small>
            </h2>
            <div className="row">
              {video.revision > 0 && (
                <button
                  className="plain"
                  aria-label="标记历史"
                  title="标记历史"
                  onClick={() => {
                    player.current.pause();
                    setShowVersions(true);
                  }}
                >
                  <History size={16} />
                </button>
              )}
              <ListFilter size={15} />
              <select
                className="mode"
                aria-label="筛选片段"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="all">全部决策</option>
                {['mistake', 'good', 'unknown'].map((d) => (
                  <option key={d} value={d}>
                    {labels[d]}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="moments">
            {visible.map((e) => (
              <div className={'moment ' + (selected === e.index ? 'active' : '')} key={e.index}>
                <button onClick={() => seek(e.frame, e.index)} className="jump">
                  <span className={`dot ${e.decision}`} />
                  <span className="stamp">
                    {time(e.frame / meta.fps, true)}
                    <small>F {e.frame}</small>
                  </span>
                  <span className="momentmain">
                    <b>{rules.find((r) => r.id === e.rule_id)?.label || e.rule_id}</b>
                    <small>
                      {e.simulation && 'EV 试算 · '}
                      {e.note || (e.source === 'motion' ? '画面变化候选 · 请回看确认' : '手动标记')}
                    </small>
                  </span>
                  <span className={'rating ' + e.decision}>
                    {labels[e.decision]}
                    <small>结果{labels[e.outcome]}</small>
                  </span>
                </button>
                <button
                  className="icon loopButton"
                  aria-label={`循环回看第 ${e.frame} 帧`}
                  aria-pressed={clip?.index === e.index}
                  title={clip?.index === e.index ? '停止循环' : '循环回看前后动作'}
                  onClick={() => {
                    seek(e.frame, e.index);
                    if (clip?.index !== e.index) setClip(e);
                  }}
                >
                  <Repeat2 size={16} />
                </button>
                <button
                  className="icon"
                  aria-label={`编辑第 ${e.frame} 帧`}
                  onClick={() => {
                    seek(e.frame, e.index);
                    setMark(e);
                  }}
                >
                  <Pencil size={15} />
                </button>
              </div>
            ))}
            {!visible.length && (
              <p className="muted pad">暂无匹配片段。播放到目标位置后点击「标记当前帧」。</p>
            )}
          </div>
        </div>
        <aside className="panel">
          <div className="tabs row">
            {[
              ['report', '复盘报告', ScanLine],
              ['coach', '问教练', MessageCircle],
            ].map(([key, label, Icon]) => (
              <button
                key={key}
                className={tab === key ? 'selected' : ''}
                onClick={() => {
                  setTab(key);
                  if (key === 'coach') setCoachOpened(true);
                }}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </div>
          <div hidden={tab !== 'report'}>
            <Diagnosis {...{ video, seek, train, tasks, go, editEvent }} />
          </div>
          <div hidden={tab !== 'coach'}>
            {coachOpened && (
              <Coach
                key={`${video.id}-${video.revision}`}
                {...{ video, seek, rules, selected, train, tasks, go }}
              />
            )}
          </div>
        </aside>
      </div>
      {showVersions && (
        <VersionsDialog
          video={video}
          close={() => setShowVersions(false)}
          restored={(next) => {
            setVideo(next);
            setShowVersions(false);
            setFilter('all');
            seek(next.events[0]?.frame || 0, next.events.length ? 0 : -1);
            refresh();
            notify('已恢复标记和对应版本的教练问答');
          }}
        />
      )}
      {mark && (
        <MarkDialog
          video={video}
          selected={mark}
          rules={rules}
          close={() => setMark(null)}
          saved={(next, frame) => {
            setVideo(next);
            setMark(null);
            setFilter('all');
            seek(
              frame,
              next.events.findIndex((e) => e.frame === frame),
            );
            refresh();
            notify('报告已按最新标记更新');
          }}
        />
      )}
    </>
  );
}
