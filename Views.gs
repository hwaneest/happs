/**
 * HAPPS 조회수 웹앱 + 관리자 통계 API
 *
 * 동작 1 — 조회수 (GET, JSONP):
 *   page(store, counter, ...)를 받아 그 페이지의 누적 조회수를 1 올리고
 *   새 값을 돌려줍니다. all=1 이면 모든 페이지의 조회수(all)도 함께 돌려줍니다.
 *   누적 값은 스크립트 속성(PropertiesService)에 저장되고,
 *   방문 한 건 한 건은 통계 시트의 'events' 탭에 한 줄씩 쌓입니다
 *   (일자별·앱별·시간대·기기·유입경로·지역 통계는 이 기록으로 계산합니다).
 *   nt=1 이면 숫자만 돌려주고 기록하지 않습니다 (관리자 본인 방문 제외용).
 *
 * 동작 2 — 관리자 API (POST, admin.html 에서 호출):
 *   key 가 스크립트 속성 ADMIN_KEY 와 같을 때만 동작합니다.
 *   action=ping     : 비밀번호·연결 확인
 *   action=stats    : 통계 계산용 집계 데이터
 *   action=setViews : 페이지의 누적 조회수 수정 (page, views)
 *   action=notices      : 공지 목록 (관리자용, 숨긴 공지 포함)
 *   action=saveNotice   : 공지 등록/수정 (id 없으면 새 공지; title, body, pinned, hidden)
 *   action=deleteNotice : 공지 삭제 (id)
 *   action=setNoticeKey : 연구원 열람 비밀번호 설정 (noticeKey). 스크립트 속성 NOTICE_KEY 에 저장됩니다.
 *   비밀번호가 연속 ADMIN_MAX_FAILS(5)번 틀리면 ADMIN_LOCK_MIN(30)분 동안 맞는 비밀번호도 받지 않습니다.
 *   (그 전에 풀려면 스크립트 속성에서 ADMIN_FAILS·ADMIN_LOCK_UNTIL 을 지우면 됩니다.)
 *
 * 동작 3 — 공지 게시판 (POST, 열람 비밀번호 필요):
 *   action=viewNotices, pw 가 스크립트 속성 NOTICE_KEY 와 같을 때만 공개 공지 목록을 돌려줍니다
 *   (고정 공지 먼저, 최신순). NOTICE_KEY 가 없으면 아무도 볼 수 없습니다.
 *   비밀번호는 저장소에 두지 않습니다. admin.html 공지 탭이나 스크립트 속성에서 설정합니다.
 *   공지는 통계 시트의 'notices' 탭에 저장됩니다. 연구원들은 index.html#notice 로 봅니다.
 *
 * 최초 설정:
 *   1) 이 코드를 붙여넣고 저장 → 함수 목록에서 setup 실행 → 권한 승인.
 *      (통계 시트가 내 드라이브에 만들어지고, 실행 로그에 시트 주소가 찍힙니다.)
 *   2) 프로젝트 설정 → 스크립트 속성 → ADMIN_KEY 에 관리자 비밀번호 추가.
 *   3) 배포 → 배포 관리 → 수정 → 버전: 새 버전 → 배포. (URL은 그대로입니다.)
 */

// ── 설정 ────────────────────────────────────────────────
// 조회수를 셀 수 있는 페이지 (index.html 의 data-views 값과 같아야 합니다)
var PAGES = ['store', 'counter', 'pomodoro', 'timer', 'gpa', 'todo', 'dday', 'age', 'checkhere', 'contact', 'workshop', 'forum', 'vote', 'subway', 'wordsim', 'wordsim-en', 'books2027', 'notice'];
var TZ = 'Asia/Seoul';
var SHEET_NAME = 'events';
var HEADERS = ['time', 'date', 'hour', 'page', 'visitor', 'new', 'device', 'browser', 'os', 'referrer', 'lang', 'country', 'region', 'city'];
var STATS_DAYS = 400;   // 관리자 화면으로 보내는 최대 기간 (일)
var RECENT = 200;       // 최근 방문 기록 줄 수
var NOTICE_SHEET = 'notices';
var NOTICE_HEADERS = ['id', 'created', 'updated', 'title', 'body', 'pinned', 'hidden'];
var NOTICE_MAX_TITLE = 200;
var NOTICE_MAX_BODY = 20000;
var ADMIN_MAX_FAILS = 5;  // 관리자 비밀번호 연속 실패 허용 횟수
var ADMIN_LOCK_MIN = 30;  // 그만큼 틀리면 잠그는 시간 (분)

// ── 엔트리 포인트 ────────────────────────────────────────
function doGet(e) {
  var params = (e && e.parameter) || {};
  return respond(params.callback, handle(params));
}

function doPost(e) {
  var params = (e && e.parameter) || {};
  if (params.action === 'viewNotices') return respond(null, viewNotices(params.pw));
  return respond(null, handleAdmin(params));
}

function respond(cb, result) {
  if (cb && /^[A-Za-z0-9_]+$/.test(cb)) {
    return ContentService
      .createTextOutput(cb + '(' + JSON.stringify(result) + ')')
      .setMimeType(ContentService.MimeType.JAVASCRIPT);
  }
  return ContentService
    .createTextOutput(JSON.stringify(result))
    .setMimeType(ContentService.MimeType.JSON);
}

// 편집기에서 한 번 실행: 통계 시트를 만들고 주소를 로그에 남깁니다.
function setup() {
  var sheet = getSheet();
  Logger.log('통계 시트: ' + sheet.getParent().getUrl());
  if (!PropertiesService.getScriptProperties().getProperty('ADMIN_KEY')) {
    Logger.log('스크립트 속성에 ADMIN_KEY(관리자 비밀번호)를 추가해 주세요.');
  }
}

// ── 조회수 ──────────────────────────────────────────────
function handle(params) {
  var page = String(params.page || '');
  if (PAGES.indexOf(page) === -1) return { ok: false, error: '알 수 없는 페이지입니다.' };
  var track = !params.nt;

  // 동시에 여러 명이 방문해도 숫자가 빠지지 않도록 잠금을 겁니다.
  var lock = LockService.getScriptLock();
  var result;
  try {
    lock.waitLock(5000);
    var props = PropertiesService.getScriptProperties();
    var views = parseInt(props.getProperty(page), 10) || 0;
    if (track) {
      views++;
      props.setProperty(page, String(views));
    }
    result = { ok: true, page: page, views: views };
    if (params.all) result.all = allViews(props);  // 홈 화면 앱 카드용
  } catch (err) {
    return { ok: false, error: String(err) };
  } finally {
    lock.releaseLock();
  }

  // 시트 기록이 실패해도 조회수 응답은 그대로 돌려줍니다.
  if (track) {
    try { logEvent(page, params); } catch (err) { result.logError = String(err); }
  }
  return result;
}

function logEvent(page, params) {
  var now = new Date();
  getSheet().appendRow([
    now,
    Utilities.formatDate(now, TZ, 'yyyy-MM-dd'),
    parseInt(Utilities.formatDate(now, TZ, 'H'), 10),
    page,
    clean(params.vid, 40),
    params.nv ? 1 : 0,
    clean(params.dev, 10),
    clean(params.br, 20),
    clean(params.os, 20),
    clean(params.ref, 80),
    clean(params.lang, 10),
    clean(params.ctry, 2),   // 국가 코드 (Vercel 이 판별, IP 는 받지 않음)
    clean(params.rgn, 10),   // 지역 코드
    clean(params.city, 40)   // 도시
  ]);
}

// ── 관리자 API ──────────────────────────────────────────
function handleAdmin(params) {
  var auth = checkAdminKey(String(params.key || ''));
  if (!auth.ok) return auth;

  try {
    if (params.action === 'ping') return { ok: true };
    if (params.action === 'stats') return stats();
    if (params.action === 'setViews') return setViews(params.page, params.views);
    if (params.action === 'notices') {
      var res = listNotices(true);
      res.noticeKeySet = !!PropertiesService.getScriptProperties().getProperty('NOTICE_KEY');
      return res;
    }
    if (params.action === 'setNoticeKey') return setNoticeKey(params.noticeKey);
    if (params.action === 'saveNotice') return saveNotice(params);
    if (params.action === 'deleteNotice') return deleteNotice(params.id);
    return { ok: false, error: '알 수 없는 요청입니다.' };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

// 비밀번호 확인 + 연속 실패 잠금. 잠긴 동안에는 맞는 비밀번호도 받지 않습니다 (대입 공격을 끊기 위해).
function checkAdminKey(given) {
  var props = PropertiesService.getScriptProperties();
  var key = props.getProperty('ADMIN_KEY');
  if (!key) return { ok: false, error: '스크립트 속성에 ADMIN_KEY가 설정되어 있지 않습니다.' };

  var lock = LockService.getScriptLock();
  lock.waitLock(5000);
  try {
    var until = parseInt(props.getProperty('ADMIN_LOCK_UNTIL'), 10) || 0;
    if (Date.now() < until) {
      var min = Math.ceil((until - Date.now()) / 60000);
      return { ok: false, auth: false, locked: true,
        error: '비밀번호를 ' + ADMIN_MAX_FAILS + '번 틀려 잠겼습니다. ' + min + '분 뒤에 다시 시도해 주세요.' };
    }
    if (given === key) {
      if (props.getProperty('ADMIN_FAILS')) props.deleteProperty('ADMIN_FAILS');
      if (until) props.deleteProperty('ADMIN_LOCK_UNTIL');
      return { ok: true };
    }
    var fails = (parseInt(props.getProperty('ADMIN_FAILS'), 10) || 0) + 1;
    if (fails >= ADMIN_MAX_FAILS) {
      props.setProperty('ADMIN_LOCK_UNTIL', String(Date.now() + ADMIN_LOCK_MIN * 60000));
      props.deleteProperty('ADMIN_FAILS');
      return { ok: false, auth: false, locked: true,
        error: '비밀번호를 ' + ADMIN_MAX_FAILS + '번 틀려 ' + ADMIN_LOCK_MIN + '분 동안 잠겼습니다.' };
    }
    props.setProperty('ADMIN_FAILS', String(fails));
    return { ok: false, auth: false,
      error: '비밀번호가 올바르지 않습니다. (남은 시도 ' + (ADMIN_MAX_FAILS - fails) + '번)' };
  } finally {
    lock.releaseLock();
  }
}

function setViews(page, value) {
  page = String(page || '');
  var n = parseInt(value, 10);
  if (PAGES.indexOf(page) === -1) return { ok: false, error: '알 수 없는 페이지입니다.' };
  if (!(n >= 0)) return { ok: false, error: '0 이상의 숫자를 입력해 주세요.' };
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(5000);
    var props = PropertiesService.getScriptProperties();
    props.setProperty(page, String(n));
    return { ok: true, cumulative: allViews(props) };
  } finally {
    lock.releaseLock();
  }
}

// events 탭을 (날짜, 페이지) 단위로 묶어서 돌려줍니다.
// 방문자 수는 기간·앱을 바꿔 가며 중복 없이 셀 수 있도록
// 방문자 번호(visitors 배열의 인덱스) 목록으로 보냅니다.
function stats() {
  var sheet = getSheet();
  var props = PropertiesService.getScriptProperties();
  var last = sheet.getLastRow();
  var rows = last > 1 ? sheet.getRange(2, 1, last - 1, HEADERS.length).getValues() : [];

  var since = Utilities.formatDate(new Date(Date.now() - STATS_DAYS * 864e5), TZ, 'yyyy-MM-dd');
  var buckets = {};
  var vidIndex = {};
  var nextVid = 0;
  var firstDate = null;

  for (var i = 0; i < rows.length; i++) {
    var r = rows[i];
    var date = r[1] instanceof Date ? Utilities.formatDate(r[1], TZ, 'yyyy-MM-dd') : String(r[1]);
    if (!firstDate || date < firstDate) firstDate = date;
    if (date < since) continue;

    var id = date + '|' + r[3];
    var b = buckets[id] || (buckets[id] = { d: date, p: r[3], v: 0, n: 0, h: {}, dev: {}, br: {}, os: {}, ref: {}, lang: {}, ctry: {}, city: {}, vs: {} });
    b.v++;
    if (r[5] == 1) b.n++;
    bump(b.h, r[2]);
    bump(b.dev, r[6] || 'unknown');
    bump(b.br, r[7] || 'unknown');
    bump(b.os, r[8] || 'unknown');
    bump(b.ref, r[9] || '(direct)');
    bump(b.lang, r[10] || 'unknown');
    bump(b.ctry, r[11] || 'unknown');
    bump(b.city, r[11] && r[13] ? r[11] + '|' + r[13] : 'unknown');
    var vid = String(r[4] || ('row' + i));
    if (!(vid in vidIndex)) vidIndex[vid] = nextVid++;
    b.vs[vidIndex[vid]] = 1;
  }

  var list = [];
  for (var k in buckets) {
    var bk = buckets[k];
    bk.vs = Object.keys(bk.vs).map(Number);
    list.push(bk);
  }

  var recent = rows.slice(-RECENT).reverse().map(function (r) {
    return {
      t: r[0] instanceof Date ? r[0].getTime() : String(r[0]),
      p: r[3], vid: String(r[4] || '').slice(0, 8), n: r[5] == 1,
      dev: r[6], br: r[7], os: r[8], ref: r[9], lang: r[10],
      ctry: r[11], rgn: r[12], city: r[13]
    };
  });

  return {
    ok: true,
    pages: PAGES,
    today: Utilities.formatDate(new Date(), TZ, 'yyyy-MM-dd'),
    firstDate: firstDate,
    totalEvents: rows.length,
    cumulative: allViews(props),
    buckets: list,
    recent: recent,
    sheetUrl: sheet.getParent().getUrl()
  };
}

// ── 공지 게시판 ─────────────────────────────────────────
// 한 줄 = 공지 하나. 시각은 밀리초 숫자, 제목·본문은 '일반 텍스트' 서식이라 수식으로 바뀌지 않습니다.
function getNoticeSheet() {
  var ss = getSheet().getParent();
  var sheet = ss.getSheetByName(NOTICE_SHEET);
  if (!sheet) {
    sheet = ss.insertSheet(NOTICE_SHEET);
    sheet.getRange(1, 1, 1, NOTICE_HEADERS.length).setValues([NOTICE_HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
    sheet.getRange('A:A').setNumberFormat('@');
    sheet.getRange('D:E').setNumberFormat('@');
  }
  return sheet;
}

function noticeRows(sheet) {
  var last = sheet.getLastRow();
  return last > 1 ? sheet.getRange(2, 1, last - 1, NOTICE_HEADERS.length).getValues() : [];
}

// 연구원 화면: 열람 비밀번호가 맞을 때만 숨기지 않은 공지를 돌려줍니다.
function viewNotices(pw) {
  var key = PropertiesService.getScriptProperties().getProperty('NOTICE_KEY');
  if (!key) return { ok: false, auth: false, error: '열람 비밀번호가 아직 설정되지 않았습니다. 관리자에게 문의해 주세요.' };
  if (String(pw || '') !== key) {
    Utilities.sleep(800);  // 비밀번호를 빠르게 대입해 보는 것을 늦춥니다.
    return { ok: false, auth: false, error: '비밀번호가 맞지 않습니다.' };
  }
  return listNotices(false);
}

function setNoticeKey(value) {
  value = String(value || '').trim();
  if (value.length < 4) return { ok: false, error: '비밀번호는 4자 이상으로 정해 주세요.' };
  PropertiesService.getScriptProperties().setProperty('NOTICE_KEY', value);
  return { ok: true };
}

function listNotices(includeHidden) {
  try {
    var list = noticeRows(getNoticeSheet())
      .filter(function (r) { return r[0] && (includeHidden || !r[6]); })
      .map(function (r) {
        return {
          id: String(r[0]), created: Number(r[1]) || 0, updated: Number(r[2]) || 0,
          title: String(r[3]), body: String(r[4]), pinned: !!r[5], hidden: !!r[6]
        };
      });
    list.sort(function (a, b) { return (b.pinned - a.pinned) || (b.created - a.created); });
    return { ok: true, notices: list, now: Date.now() };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

function saveNotice(params) {
  var title = String(params.title || '').trim().slice(0, NOTICE_MAX_TITLE);
  var body = String(params.body || '').replace(/\r\n/g, '\n').trim().slice(0, NOTICE_MAX_BODY);
  if (!title) return { ok: false, error: '제목을 입력해 주세요.' };
  var pinned = params.pinned === '1' || params.pinned === 'true';
  var hidden = params.hidden === '1' || params.hidden === 'true';
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(5000);
    var sheet = getNoticeSheet();
    var now = Date.now();
    var id = String(params.id || '');
    if (id) {
      var rows = noticeRows(sheet);
      for (var i = 0; i < rows.length; i++) {
        if (String(rows[i][0]) === id) {
          sheet.getRange(i + 2, 3, 1, 5).setValues([[now, title, body, pinned, hidden]]);
          return { ok: true, id: id };
        }
      }
      return { ok: false, error: '수정할 공지를 찾지 못했습니다. 새로고침해 주세요.' };
    }
    id = now.toString(36) + Math.random().toString(36).slice(2, 6);
    sheet.appendRow([id, now, now, title, body, pinned, hidden]);
    return { ok: true, id: id };
  } finally {
    lock.releaseLock();
  }
}

function deleteNotice(id) {
  id = String(id || '');
  var lock = LockService.getScriptLock();
  try {
    lock.waitLock(5000);
    var sheet = getNoticeSheet();
    var rows = noticeRows(sheet);
    for (var i = 0; i < rows.length; i++) {
      if (String(rows[i][0]) === id) {
        sheet.deleteRow(i + 2);
        return { ok: true };
      }
    }
    return { ok: false, error: '삭제할 공지를 찾지 못했습니다.' };
  } finally {
    lock.releaseLock();
  }
}

// ── 유틸 ────────────────────────────────────────────────

// 모든 페이지의 누적 조회수를 { page: views } 로 돌려줍니다.
function allViews(props) {
  var all = {};
  for (var i = 0; i < PAGES.length; i++) {
    all[PAGES[i]] = parseInt(props.getProperty(PAGES[i]), 10) || 0;
  }
  return all;
}

// 통계 시트를 열고, 없으면 내 드라이브에 새로 만듭니다.
function getSheet() {
  var props = PropertiesService.getScriptProperties();
  var id = props.getProperty('STATS_SHEET_ID');
  var ss = id ? SpreadsheetApp.openById(id) : null;
  if (!ss) {
    ss = SpreadsheetApp.create('HAPPS 통계');
    ss.setSpreadsheetTimeZone(TZ);
    props.setProperty('STATS_SHEET_ID', ss.getId());
  }
  var sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.getSheets()[0];
    sheet.setName(SHEET_NAME);
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
    sheet.setFrozenRows(1);
    sheet.getRange('B:B').setNumberFormat('@');  // 날짜가 시간대에 따라 바뀌지 않도록 글자로 저장
  }
  // 나중에 맨 끝에 추가한 열(지역 등)의 제목이 비어 있으면 채웁니다.
  if (sheet.getRange(1, HEADERS.length).getValue() === '') {
    sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold');
  }
  return sheet;
}

function bump(obj, key) {
  obj[key] = (obj[key] || 0) + 1;
}

// 사용자 입력을 시트에 넣기 전에 다듬습니다 (수식으로 해석되지 않도록 = + - @ 시작 제거).
function clean(v, max) {
  return String(v || '').replace(/^[=+\-@]+/, '').slice(0, max);
}
