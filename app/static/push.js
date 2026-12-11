/* 폰 알림 켜기: <button data-push="admin|me"> 를 누르면 알림 허락 → 구독 저장 */
(function () {
  var ua = navigator.userAgent, ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var standalone = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  var ok = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  function b64(s) { s = s.replace(/-/g, '+').replace(/_/g, '/'); var p = '='.repeat((4 - s.length % 4) % 4), r = atob(s + p), a = new Uint8Array(r.length); for (var i = 0; i < r.length; i++) a[i] = r.charCodeAt(i); return a; }
  function reg() { return navigator.serviceWorker.register('/sw.js').then(function () { return navigator.serviceWorker.ready; }); }
  function say(box, t, cls) { var m = box.querySelector('[data-push-msg]'); if (m) { m.textContent = t; m.className = 'pmsg ' + (cls || ''); m.hidden = !t; } }
  function state(box, on) {
    box.classList.toggle('on', !!on);
    var b = box.querySelector('[data-push]'); if (b) b.textContent = on ? (b.dataset.on || '알림 켜짐 ✓') : (b.dataset.off || b.textContent);
    var t = box.querySelector('[data-push-test]'); if (t) t.hidden = !on;
  }
  function subscribe(who) {           /* 알림 허락 → 구독 저장. 성공하면 true */
    return Notification.requestPermission().then(function (p) {
      if (p !== 'granted') throw new Error('deny');
      return Promise.all([reg(), fetch('/push/key').then(function (r) { return r.json(); })]);
    }).then(function (x) {
      var r = x[0], key = x[1].key;
      return r.pushManager.getSubscription().then(function (s) { return s || r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(key) }); });
    }).then(function (s) {
      return fetch('/push/sub', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ who: who, sub: s.toJSON() }) });
    }).then(function (r) {
      if (!r.ok) throw new Error('save');
      document.dispatchEvent(new CustomEvent('jkpush', { detail: { who: who, on: true } }));
      return true;
    });
  }
  window.jkPush = { ok: ok, ios: ios, standalone: standalone, on: subscribe,
    isOn: function () { if (!ok || Notification.permission !== 'granted') return Promise.resolve(false);
      return reg().then(function (r) { return r.pushManager.getSubscription(); }).then(function (s) { return !!s; }).catch(function () { return false; }); } };
  function show(box, on) { if (box.hasAttribute('data-hide-on')) box.hidden = !!on; }
  document.querySelectorAll('[data-push-box]').forEach(function (box) {
    var btn = box.querySelector('[data-push]'), who = btn.dataset.push;
    btn.dataset.off = btn.textContent;
    document.addEventListener('jkpush', function (e) { if (e.detail.who === who) { state(box, e.detail.on); show(box, e.detail.on); } });
    if (!ok) {
      if (box.hasAttribute('data-hide-on')) { box.hidden = true; return; }    /* 알림을 못 받는 곳에선 첫 화면 카드는 숨김 */
      if (ios && !standalone) say(box, '아이폰은 먼저 "홈 화면에 추가"로 앱을 깐 뒤, 그 앱에서 이 버튼을 눌러 주세요.', 'warn');
      else say(box, '이 브라우저는 알림을 받을 수 없어요. 크롬이나 삼성 인터넷에서 열어 주세요.', 'warn');
      btn.disabled = true; return;
    }
    reg().then(function (r) { return r.pushManager.getSubscription(); }).then(function (s) {
      show(box, !!(s && Notification.permission === 'granted'));
      if (s && Notification.permission === 'granted') {
        state(box, true);
        fetch('/push/sub', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ who: who, sub: s.toJSON() }) });
      }
    }).catch(function () {});
    btn.addEventListener('click', function () {
      if (box.classList.contains('on')) {        // 끄기
        reg().then(function (r) { return r.pushManager.getSubscription(); }).then(function (s) {
          if (!s) return;
          fetch('/push/unsub', { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify({ who: who, endpoint: s.endpoint }) });
        }).then(function () { state(box, false); show(box, false); say(box, '이 기기로 오는 알림을 껐어요.'); });
        return;
      }
      btn.disabled = true; say(box, '');
      subscribe(who).then(function () {
        state(box, true); say(box, box.dataset.done || '알림을 켰어요.', 'ok');
        if (box.hasAttribute('data-hide-on')) setTimeout(function () { box.hidden = true; }, 2500);
      }).catch(function (e) {
        say(box, e && e.message === 'deny' ? '알림이 막혀 있어요. 휴대폰 설정 > 애플리케이션 > Chrome(또는 이 앱) > 알림에서 허용해 주세요.' : '알림을 켜지 못했어요. 잠시 뒤 다시 눌러 주세요.', 'warn');
      }).then(function () { btn.disabled = false; });
    });
    var test = box.querySelector('[data-push-test]');
    if (test) test.addEventListener('click', function () {
      test.disabled = true;
      fetch(test.dataset.pushTest, { method: 'POST', credentials: 'same-origin' }).then(function (r) { return r.json(); })
        .then(function (j) { say(box, j.n ? '테스트 알림을 보냈어요. 몇 초 안에 떠요.' : '알림 받을 기기가 없어요. 먼저 알림을 켜 주세요.', j.n ? 'ok' : 'warn'); })
        .catch(function () { say(box, '보내지 못했어요.', 'warn'); }).then(function () { test.disabled = false; });
    });
  });
})();
