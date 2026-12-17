/* 청구 보내기: 사진 줄이기 → 진행 화면 → 실패하면 다시 보내기 (data-send 가 붙은 form) */
(function () {
  var MAX = 2000, Q = 0.85;

  function overlay() {
    var o = document.getElementById('sendov');
    if (o) return o;
    o = document.createElement('div');
    o.id = 'sendov';
    o.setAttribute('role', 'dialog');
    o.setAttribute('aria-modal', 'true');
    o.setAttribute('aria-live', 'polite');
    o.innerHTML =
      '<div class="sov-in">' +
      '<div class="sov-spin" aria-hidden="true"></div>' +
      '<h2 id="sov-t">보내는 중이에요</h2>' +
      '<p id="sov-m">사진 크기에 따라 <b>30초~1분</b> 걸릴 수 있어요.<br>화면을 닫거나 뒤로 가지 말고 기다려 주세요.</p>' +
      '<div class="sov-bar" aria-hidden="true"><i id="sov-p"></i></div>' +
      '<p class="sov-step" id="sov-s">사진 준비 중</p>' +
      '<div class="sov-act" id="sov-a" hidden>' +
      '<button type="button" class="btn" id="sov-retry">다시 보내기</button>' +
      '<button type="button" class="btn ghost" id="sov-close">닫기</button>' +
      '</div></div>';
    document.body.appendChild(o);
    document.getElementById('sov-close').onclick = function () { o.hidden = true; };
    return o;
  }
  function set(t, m, step, pct) {
    if (t != null) document.getElementById('sov-t').textContent = t;
    if (m != null) document.getElementById('sov-m').innerHTML = m;
    if (step != null) document.getElementById('sov-s').textContent = step;
    if (pct != null) document.getElementById('sov-p').style.width = pct + '%';
  }

  function shrink(file) {
    return new Promise(function (ok) {
      if (!/^image\/(jpeg|png|webp)$/i.test(file.type) || file.size < 600 * 1024) return ok(file);
      var url = URL.createObjectURL(file), img = new Image();
      img.onload = function () {
        var r = Math.min(1, MAX / Math.max(img.naturalWidth, img.naturalHeight));
        var c = document.createElement('canvas');
        c.width = Math.round(img.naturalWidth * r); c.height = Math.round(img.naturalHeight * r);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        c.toBlob(function (b) {
          if (!b || b.size >= file.size) return ok(file);
          ok(new File([b], file.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' }));
        }, 'image/jpeg', Q);
      };
      img.onerror = function () { URL.revokeObjectURL(url); ok(file); };   // 못 읽는 형식은 그대로
      img.src = url;
    });
  }

  function build(form, submitter) {
    var fd = new FormData(), jobs = [];
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || el.disabled) return;
      if (el.type === 'file') {
        Array.prototype.forEach.call(el.files, function (f) {
          jobs.push((form.hasAttribute('data-shrink') ? shrink(f) : Promise.resolve(f)).then(function (g) { fd.append(el.name, g, g.name); }));
        });
      } else if ((el.type === 'checkbox' || el.type === 'radio') && !el.checked) {
      } else if (el.type !== 'submit' && el.type !== 'button') {
        fd.append(el.name, el.value);
      }
    });
    (form._photos || []).forEach(function (f) {      // 사진 올리기·촬영하기로 모은 사진
      jobs.push(shrink(f).then(function (g) { fd.append('photos', g, g.name); }));
    });
    if (submitter && submitter.name) fd.append(submitter.name, submitter.value);
    return Promise.all(jobs).then(function () { return fd; });
  }

  var TITLE = '보내는 중이에요', NEXT = '청구서 만들고 메일 보내는 중';
  function send(action, fd, onFail) {
    var o = overlay(); o.hidden = false;
    document.getElementById('sov-a').hidden = true;
    o.querySelector('.sov-spin').hidden = false; o.querySelector('.sov-bar').style.display = '';
    set(TITLE, '사진 크기에 따라 <b>30초~1분</b> 걸릴 수 있어요.<br>화면을 닫거나 뒤로 가지 말고 기다려 주세요.', '사진 올리는 중', 5);
    var x = new XMLHttpRequest();
    x.open('POST', action);
    x.timeout = 180000;
    x.upload.onprogress = function (e) {
      if (e.lengthComputable) set(null, null, '사진 올리는 중 ' + Math.round(e.loaded / e.total * 100) + '%', 5 + e.loaded / e.total * 60);
    };
    x.upload.onload = function () { set(null, null, NEXT, 75); };
    x.onload = function () {
      if (x.status >= 200 && x.status < 400) {
        set(null, null, '완료', 100);
        location.href = x.responseURL || action;
      } else {
        var tok = x.getResponseHeader('X-Retry-Tok');
        onFail(tok ? '/send/' + tok : null);
      }
    };
    x.onerror = x.ontimeout = function () { onFail(null); };
    x.send(fd);
  }

  function fail(retry) {
    var o = overlay();
    o.querySelector('.sov-spin').hidden = true; o.querySelector('.sov-bar').style.display = 'none';
    set('보내지 못했어요', '인터넷 연결이 약하거나 잠시 문제가 생겼어요.<br>올린 내용은 그대로 있으니 <b>다시 보내기</b>를 눌러 주세요.', '', 0);
    var a = document.getElementById('sov-a'); a.hidden = false;
    document.getElementById('sov-retry').onclick = retry;
    document.getElementById('sov-retry').focus();
  }

  Array.prototype.forEach.call(document.querySelectorAll('form[data-send]'), function (form) {
    var sub = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
    form.addEventListener('submit', function (e) {
      if (!window.FormData || !window.XMLHttpRequest) return;   // 아주 오래된 브라우저는 그냥 보냄
      e.preventDefault();
      if (form._check && !form._check()) return;   // 사진이 없으면 보내지 않고 안내
      var submitter = e.submitter;
      var est = submitter && submitter.value === 'estimate';
      TITLE = est ? '계산하는 중이에요' : '보내는 중이에요';
      NEXT = est ? '예상 금액 계산하는 중' : '청구서 만들고 메일 보내는 중';
      var o = overlay(); o.hidden = false; o.querySelector('.sov-spin').hidden = false; o.querySelector('.sov-bar').style.display = '';
      document.getElementById('sov-a').hidden = true;
      set(TITLE, '사진 크기에 따라 <b>30초~1분</b> 걸릴 수 있어요.<br>화면을 닫거나 뒤로 가지 말고 기다려 주세요.', '사진 준비 중', 3);
      build(form, submitter).then(function (fd) {
        if (form.getAttribute('action') === '/claim') fd.append('sub_id', sub);
        var go = function (url, body) {
          send(url, body, function (tokUrl) {
            fail(function () { tokUrl ? go(tokUrl, new FormData()) : go(url, body); });
          });
        };
        go(form.getAttribute('action'), fd);
      });
    });
  });
})();
