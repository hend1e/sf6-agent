import { useEffect, useRef, useState } from 'react';
import { X, UploadCloud, Film, ArrowUpRight, LoaderCircle, Trash2 } from 'lucide-react';
import { date, labels, request, score, time, upload } from './api';
import Simulation from './simulation';

export function Dialog({ title, close, children, busy }) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
      onClick={(e) => {
        if (e.target === ref.current && !busy) close();
      }}
    >
      <section className="modal">
        <div className="row apart">
          <h2>{title}</h2>
          <button className="icon" aria-label="关闭" disabled={busy} onClick={close}>
            <X size={20} />
          </button>
        </div>
        {children}
      </section>
    </dialog>
  );
}

export function MatchResult({ value = 'unknown' }) {
  return (
    <label>
      对局结果
      <select name="match_result" defaultValue={value}>
        <option value="unknown">暂未记录</option>
        <option value="win">胜利</option>
        <option value="loss">失败</option>
        <option value="draw">平局</option>
      </select>
    </label>
  );
}

export function UploadDialog({ close, task, opened }) {
  const [file, setFile] = useState(null);
  const [title, setTitle] = useState(task ? `${task.title} · 复测` : '');
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState('');
  const [hover, setHover] = useState(false);
  const busy = progress != null;
  const demo = task?.source === 'demo';
  function choose(selected) {
    if (!selected || busy) return;
    setError('');
    if (selected.size > 5 * 1024 ** 3 || !selected.size) {
      setFile(null);
      setError('请选择 5 GiB 以内的有效视频');
      return;
    }
    setFile(selected);
    if (!task) setTitle(selected.name.replace(/\.[^.]+$/, '').slice(0, 100));
  }
  async function submit(event, example = false) {
    event.preventDefault();
    if (busy) return;
    setError('');
    setProgress(0);
    try {
      let result;
      if (example) {
        result = await request('/videos/demo' + (task ? `?parent_task=${task.id}` : ''), 'POST');
      } else {
        const body = new FormData(event.currentTarget);
        body.set('file', file);
        if (task) body.set('parent_task', task.id);
        result = await upload(body, setProgress);
      }
      opened(result.video_id);
    } catch (e) {
      setError(e.message);
      setProgress(null);
    }
  }
  return (
    <Dialog title={task ? `复测 · ${task.title}` : '上传对局录像'} close={close} busy={busy}>
      {task && (
        <p className="muted">
          {demo
            ? '使用第二段预标注样例，对比同一项训练前后的表现。'
            : '上传一段新的对局，标注相同类型的事件后查看变化。'}
        </p>
      )}
      {!demo && (
        <form onSubmit={submit}>
          <label
            className={'drop ' + (hover ? 'hover' : '')}
            onDragOver={(e) => {
              e.preventDefault();
              setHover(true);
            }}
            onDragLeave={() => setHover(false)}
            onDrop={(e) => {
              e.preventDefault();
              setHover(false);
              choose(e.dataTransfer.files[0]);
            }}
          >
            <input
              type="file"
              accept="video/*,.mkv,.mov"
              disabled={busy}
              onChange={(e) => choose(e.target.files[0])}
            />
            {file ? <Film /> : <UploadCloud />}
            <strong>{file ? file.name : '拖入录像，或点击选择文件'}</strong>
            <small>
              {file
                ? `${(file.size / 1048576).toFixed(1)} MB · 点击更换`
                : 'MP4 / MOV / MKV / WebM · 最长 30 分钟 · 最大 5 GiB'}
            </small>
          </label>
          <label>
            录像标题
            <input
              name="title"
              value={title}
              required
              maxLength={100}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="例如 排位赛 · 第三场"
            />
          </label>
          <div className="formgrid">
            <label>
              我方角色
              <input name="player" required maxLength={40} defaultValue={task?.player || '我方'} />
            </label>
            <label>
              对方角色
              <input name="opponent" required maxLength={40} defaultValue={task?.opponent || '对手'} />
            </label>
            <label>
              位置
              <select name="side" defaultValue={task?.side || 'P1'}>
                <option>P1</option>
                <option>P2</option>
              </select>
            </label>
          </div>
          <MatchResult />
          <button className="primary wide" disabled={busy || !file}>
            {busy ? `正在处理 ${progress}%` : '上传并解析'} <ArrowUpRight size={18} />
          </button>
        </form>
      )}
      {(!task || demo) && (
        <button
          className={(demo ? 'primary' : 'plain') + ' wide'}
          disabled={busy}
          onClick={(e) => submit(e, true)}
        >
          {busy && <LoaderCircle className="spin" size={15} />}{' '}
          {demo ? '生成复测样例' : '使用演示录像体验复盘'}
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

export function MarkDialog({ video, selected, rules, close, saved }) {
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [frame, setFrame] = useState(selected.frame);
  const [simulation, setSimulation] = useState(selected.simulation || null);
  const [rule, setRule] = useState(selected.rule_id || rules[0]?.id);
  async function apply(event, remove = false) {
    event.preventDefault();
    const events = video.events.filter((_, i) => i !== selected.index);
    if (!remove) {
      if (simulation && !Object.values(simulation.weights).some((weight) => weight > 0)) {
        setError('请至少填写一个大于零的动作权重');
        return;
      }
      const data = Object.fromEntries(new FormData(event.currentTarget));
      events.push({ ...data, frame: Number(frame), source: 'manual', simulation });
    }
    setBusy(true);
    try {
      const result = await request(`/videos/${video.id}/events`, 'PUT', {
        revision: video.revision,
        events,
      });
      saved(result, Number(frame));
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Dialog title={selected.index == null ? '添加关键帧' : '修正标记'} close={close} busy={busy}>
      <form onSubmit={apply}>
        <div className="formgrid two">
          <label>
            帧号 · {time(frame / video.meta.fps, true)}
            <input
              type="number"
              min="0"
              max={video.meta.frames - 1}
              name="frame"
              required
              value={frame}
              onChange={(e) => setFrame(e.target.value)}
            />
          </label>
          <label>
            训练类型
            <select name="rule_id" value={rule} onChange={(e) => setRule(e.target.value)}>
              {rules.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="formgrid two">
          {[
            ['decision', '决策质量', ['unknown', 'good', 'mistake']],
            ['outcome', '实际结果', ['unknown', 'success', 'failure']],
          ].map(([key, label, options]) => (
            <label key={key}>
              {label}
              <select name={key} defaultValue={selected[key] || 'unknown'}>
                {options.map((o) => (
                  <option key={o} value={o}>
                    {labels[o]}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <label>
          复盘笔记
          <textarea
            name="note"
            rows="3"
            maxLength={250}
            defaultValue={selected.note}
            placeholder="当时看到了什么，为什么这样选择？"
          />
        </label>
        <Simulation
          value={simulation}
          onChange={setSimulation}
          suggested={
            { anti_air: 'jump_in', corner: 'corner_defense', drive: 'drive_rush_defense' }[rule] ||
            'wakeup'
          }
        />
        <div className="row apart">
          {selected.index != null && (
            <button
              type="button"
              className="plain danger"
              disabled={busy}
              onClick={(e) => apply(e, true)}
            >
              <Trash2 size={15} />
              移除标记
            </button>
          )}
          <button className="primary push" disabled={busy}>
            保存并更新报告
          </button>
        </div>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </Dialog>
  );
}

export function VersionsDialog({ video, close, restored }) {
  const [versions, setVersions] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const url = '/videos/' + video.id + '/versions';
  useEffect(() => {
    let active = true;
    request(url)
      .then((rows) => {
        if (active) setVersions(rows);
      })
      .catch((e) => setError(e.message));
    return () => {
      active = false;
    };
  }, [url]);
  async function restore(revision) {
    setBusy(true);
    try {
      const next = await request(url + '/' + revision + '/restore', 'POST', {
        revision: video.revision,
      });
      restored(next);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Dialog title="标记历史" close={close} busy={busy}>
      <p className="muted">
        当前版本 V{video.revision}。恢复会生成新版本，带回当时的标记和教练回答。当前版本也会保留。
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!versions && !error && <p>正在读取…</p>}
      {versions?.length === 0 && <p>暂时没有可恢复的历史版本。</p>}
      {versions?.map((v) => (
        <div key={v.revision} className="versionRow row apart">
          <div>
            <b>
              V{v.revision} · {v.total} 处标记 · {score(v.score)}
            </b>
            <small>
              {date(v.saved_at)} 保存 · {v.turns} 条问答
            </small>
          </div>
          <button className="secondary compact" disabled={busy} onClick={() => restore(v.revision)}>
            恢复 V{v.revision}
          </button>
        </div>
      ))}
    </Dialog>
  );
}
