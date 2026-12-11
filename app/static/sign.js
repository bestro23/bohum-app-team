/* 손가락 서명: <div data-sign> 안의 canvas에 그리면 hidden input[name=sign]에 그림(PNG)이 담겨요.
   서명은 청구서를 만들 때만 쓰고 저장하지 않아요. */
(function () {
  document.querySelectorAll('[data-sign]').forEach(function (box) {
    var cv = box.querySelector('canvas'), out = box.querySelector('input[name=sign]'), ph = box.querySelector('.sg-ph');
    var clr = box.querySelector('.sg-clear'), ctx = cv.getContext('2d'), drawing = false, last = null, inked = 0;
    function size() {
      var r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
      var keep = inked ? cv.toDataURL() : null;
      cv.width = Math.round(r.width * d); cv.height = Math.round(r.height * d);
      ctx.setTransform(d, 0, 0, d, 0, 0);
      ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#141838';
      if (keep) { var im = new Image(); im.onload = function () { ctx.drawImage(im, 0, 0, r.width, r.height); }; im.src = keep; }
    }
    function pos(e) { var r = cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top, p: e.pressure || 0.5 }; }
    function save() { out.value = inked > 6 ? cv.toDataURL('image/png') : ''; box.classList.toggle('done', !!out.value); }
    cv.addEventListener('pointerdown', function (e) {
      e.preventDefault(); cv.setPointerCapture(e.pointerId); drawing = true; last = pos(e);
      if (ph) ph.hidden = true;
      ctx.beginPath(); ctx.arc(last.x, last.y, 1.4, 0, Math.PI * 2); ctx.fillStyle = '#141838'; ctx.fill();
    });
    cv.addEventListener('pointermove', function (e) {
      if (!drawing) return; e.preventDefault();
      var p = pos(e), dx = p.x - last.x, dy = p.y - last.y, v = Math.min(1, Math.sqrt(dx * dx + dy * dy) / 18);
      ctx.lineWidth = 3.6 - v * 1.6;                 /* 빨리 그으면 가늘게 (펜 느낌) */
      ctx.beginPath(); ctx.moveTo(last.x, last.y);
      ctx.quadraticCurveTo(last.x, last.y, (last.x + p.x) / 2, (last.y + p.y) / 2); ctx.lineTo(p.x, p.y); ctx.stroke();
      last = p; inked++;
    });
    function end() { if (!drawing) return; drawing = false; save(); }
    cv.addEventListener('pointerup', end); cv.addEventListener('pointercancel', end); cv.addEventListener('pointerleave', end);
    if (clr) clr.addEventListener('click', function () {
      ctx.clearRect(0, 0, cv.width, cv.height); inked = 0; out.value = ''; box.classList.remove('done'); if (ph) ph.hidden = false;
    });
    var lastW = 0;
    function maybe() { var w = Math.round(cv.getBoundingClientRect().width); if (w && w !== lastW && !drawing) { lastW = w; size(); } }
    maybe(); window.addEventListener('resize', maybe);   /* 휴대폰 주소창이 들어갔다 나올 때(높이만 바뀜)는 다시 그리지 않음 */
  });
})();
