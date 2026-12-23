/*
 * 活动日程页 · 交互脚本
 * 日期标签与日程卡由 src/sessions-data.js（window.SCHEDULE_FEED）渲染；
 * 点日程卡把场次写进预约面板，点「提交预约」给出本机回执。全程不发网络请求。
 *
 * 状态：
 *   day     当前日期
 *   picked  已选场次编号（换日期不清空；再点同一张卡取消）
 *   booked  已预约的场次编号集合
 */
(() => {
  'use strict';

  const FEED = window.SCHEDULE_FEED;
  if (!FEED || !Array.isArray(FEED.days) || !Array.isArray(FEED.sessions)) {
    return;
  }

  const COPY = {
    emptyName: '还没有选场次',
    emptyWhen: '点左边的日程卡选一场',
    emptyBy: '分享人：—',
    emptyPlace: '地点：—',
    idleNote: '演示页面：信息只留在本机，不会提交到任何服务器。',
    button: '提交预约',
    buttonBooked: '已预约 · ',
    tally: (day, n) => `${day.short} 当天 ${n} 场 · 全周共 ${FEED.sessions.length} 场`,
    whenLine: (day, s) => `${day.cn} ${s.time}`,
    byLine: (s) => `分享人：${s.speaker}`,
    placeLine: (s) => `地点：${s.room}`,
    receipt: (day, s) => `已预约 ${s.session_id} · ${day.cn} ${s.time.split('–')[0]}（演示，未提交）`,
  };

  const state = { day: FEED.days[0].date, picked: null, booked: new Set() };

  const strip = document.getElementById('daytabs');
  const list = document.getElementById('sessionlist');
  const panel = {
    name: document.getElementById('rsvp-pick-name'),
    when: document.getElementById('rsvp-pick-when'),
    by: document.getElementById('rsvp-pick-by'),
    place: document.getElementById('rsvp-pick-place'),
  };
  const note = document.getElementById('rsvp-msg');
  const go = document.getElementById('rsvp-go');

  const dayInfo = (date) => FEED.days.find((d) => d.date === date);
  const talkById = (id) => FEED.sessions.find((s) => s.session_id === id) || null;
  const talksOf = (date) => FEED.sessions
    .filter((s) => s.date === date)
    .sort((a, b) => a.time.localeCompare(b.time));

  function piece(node, className, text) {
    const el = document.createElement('span');
    el.dataset.node = node;
    el.className = className;
    el.textContent = text;
    return el;
  }

  function buildStrip() {
    FEED.days.forEach((day, index) => {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.id = `chip-${index + 1}`;
      chip.dataset.node = chip.id;
      chip.dataset.day = day.date;
      chip.className = 'chip';
      chip.style.setProperty('--i', String(index + 1));
      chip.setAttribute('role', 'tab');
      chip.append(
        piece(`${chip.id}-day`, 'chip__day', day.cn),
        piece(`${chip.id}-num`, 'chip__num', `${day.count} 场`),
        piece(`${chip.id}-wk`, 'chip__wk', day.weekday),
      );
      strip.append(chip);
    });
  }

  function paintStrip() {
    for (const chip of strip.querySelectorAll('.chip')) {
      chip.setAttribute('aria-selected', chip.dataset.day === state.day ? 'true' : 'false');
    }
  }

  function buildList() {
    const day = dayInfo(state.day);
    const rows = talksOf(state.day);
    list.replaceChildren();
    rows.forEach((s, index) => {
      const id = `talk-${index + 1}`;
      const talk = document.createElement('button');
      talk.type = 'button';
      talk.id = id;
      talk.dataset.node = id;
      talk.dataset.session = s.session_id;
      talk.className = 'talk';
      talk.style.setProperty('--i', String(index + 1));
      const when = piece(`${id}-when`, 'talk__when', '');
      when.append(
        piece(`${id}-day`, 'talk__day', `${day.cn} ${day.weekday}`),
        piece(`${id}-clock`, 'talk__clock', s.time),
        piece(`${id}-place`, 'talk__place', s.room),
      );
      talk.append(
        when,
        piece(`${id}-name`, 'talk__name', s.title),
        piece(`${id}-by`, 'talk__by', COPY.byLine(s)),
        piece(`${id}-code`, 'talk__code', s.session_id),
      );
      list.append(talk);
    });
    list.append(piece('tally', 'tally', COPY.tally(day, rows.length)));
  }

  function paintTalks() {
    for (const talk of list.querySelectorAll('.talk')) {
      const id = talk.dataset.session;
      talk.setAttribute('aria-pressed', id === state.picked ? 'true' : 'false');
      talk.dataset.booked = state.booked.has(id) ? 'true' : 'false';
    }
  }

  function paintPanel() {
    const s = state.picked ? talkById(state.picked) : null;
    const done = !!s && state.booked.has(s.session_id);
    if (s) {
      const day = dayInfo(s.date);
      panel.name.textContent = s.title;
      panel.when.textContent = COPY.whenLine(day, s);
      panel.by.textContent = COPY.byLine(s);
      panel.place.textContent = COPY.placeLine(s);
      note.textContent = done ? COPY.receipt(day, s) : COPY.idleNote;
    } else {
      panel.name.textContent = COPY.emptyName;
      panel.when.textContent = COPY.emptyWhen;
      panel.by.textContent = COPY.emptyBy;
      panel.place.textContent = COPY.emptyPlace;
      note.textContent = COPY.idleNote;
    }
    go.textContent = done ? `${COPY.buttonBooked}${s.session_id}` : COPY.button;
    go.disabled = !s || done;
    go.setAttribute('aria-disabled', go.disabled ? 'true' : 'false');
    go.dataset.done = done ? 'true' : 'false';
  }

  strip.addEventListener('click', (ev) => {
    const chip = ev.target.closest('.chip');
    if (!chip || chip.dataset.day === state.day) {
      return;
    }
    state.day = chip.dataset.day;
    paintStrip();
    buildList();
    paintTalks();
    paintPanel();
  });

  list.addEventListener('click', (ev) => {
    const talk = ev.target.closest('.talk');
    if (!talk) {
      return;
    }
    const id = talk.dataset.session;
    state.picked = state.picked === id ? null : id;
    paintTalks();
    paintPanel();
  });

  go.addEventListener('click', () => {
    if (go.disabled || !state.picked) {
      return;
    }
    state.booked.add(state.picked);
    paintTalks();
    paintPanel();
  });

  buildStrip();
  paintStrip();
  buildList();
  paintTalks();
  paintPanel();
})();
