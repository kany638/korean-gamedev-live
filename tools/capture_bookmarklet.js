/* "캘린더로 보내기" bookmarklet (readable source; tools/build_capture_page.py turns it
   into the link on site/capture.html).

   Runs only when the owner clicks it, on a careers page the owner opened in their
   own browser (Nexon, NC, Neople, Gravity …). It scrolls the list so every card
   loads, reads the job cards on that page — link, title, and the card's short
   text (company, 신입/경력, dates) — keeps development-related ones, and shows a
   small panel; its button opens a pre-filled GitHub issue in the calendar
   repository. Nothing is sent until the owner presses "Submit new issue". It never
   logs in, calls a site's API, or reads anything but the visible page. On a single
   posting's page it sends that posting. Large lists go in parts (button 1/2, 2/2). */
(async () => {
  // VERSION is shown in the panel, so an old copy of the bookmark is easy to spot.
  const REPO = 'kany638/korean-gamedev-live', LABEL = 'calendar-capture', MAX_URL = 7000, ID = 'calendar-capture-panel', VERSION = 3;
  const ROLE = /프로그래머|프로그래밍|programming|개발|엔지니어|engineer|developer|programmer|클라이언트|client|서버|server|(?<![A-Za-z])TA(?![A-Za-z])|테크니컬|technical|언리얼|unreal|유니티|unity|엔진|engine|(?<![A-Za-z])AI(?![A-Za-z])|인턴|intern|신입|공채|채용연계|R&D/i;
  const POSTING = /\/recruit\/(?:notice\/|view\/|detail\/)?\d+|\/apply\/view\/\d+|jobopening\/(?:view|detail)|[?&](?:no|seq|idx|uid|id|jobid|recruitno|annoid|anno_id|noticeid|rno)=\d{2,}|\/(?:jobs?|positions?|careers?|o)\/[\w-]*\d{3,}/i;
  const KEEP = /^(?:no|seq|idx|uid|id|jobid|job_id|recruitno|recruit_no|annoid|anno_id|noticeid|notice_id|rno|companyid|corpcode|gi_no|rec_idx)$/i;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  // Card badges next to a title ("D-10", dates, 상시, 관심 공고) are not the title.
  const BADGE = /^(?:D\s*-\s*\d+|D-?day|오늘\s*마감|상시(?:채용)?|마감|채용\s*완료\s*시|NEW|HOT|관심\s*공고|\d{4}[.\-/]\s*\d{1,2}[.\-/]\s*\d{1,2}.*)$/i;
  const titleOf = (root, groups) => {
    for (const sel of groups) {
      for (const el of root.querySelectorAll(sel)) {
        const t = clean(el.innerText);
        if (t.length >= 4 && t.length <= 160 && !BADGE.test(t)) return t;
      }
    }
    return '';
  };
  const tidy = href => {
    const u = new URL(href, location.href);
    u.hash = '';
    [...u.searchParams.keys()].forEach(k => { if (!KEEP.test(k)) u.searchParams.delete(k); });
    return u.href;
  };
  const old = document.getElementById(ID);
  if (old) old.remove();
  const panel = document.createElement('div');
  panel.id = ID;
  panel.style.cssText = 'position:fixed;top:16px;right:16px;z-index:2147483647;background:#fff;color:#111;border:1px solid #888;' +
    'border-radius:10px;padding:14px 16px;font:14px/1.5 -apple-system,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.25);max-width:320px';
  panel.textContent = '공고 목록을 끝까지 불러오는 중…';
  document.body.appendChild(panel);
  if (location.hostname === 'kany638.github.io') {
    // Clicked on the install page or the dashboard, not on a careers site.
    panel.textContent = '여기는 설치 페이지입니다. 넥슨·NC·네오플·그라비티의 채용 공고 목록을 연 뒤, 북마크 바의 캘린더로 보내기를 눌러 주세요.';
    setTimeout(() => panel.remove(), 8000);
    return;
  }
  // Lists that load more cards as you scroll (NC, Nexon: 15 at a time, when the
  // end of the list comes into view). Scroll down a little at a time, as a person
  // would. At the bottom, go back up a few screens and come down again, which
  // makes a stalled loader fire (Nexon stopped at 90 of 120 without this), and
  // stop once three such rounds have added nothing.
  const cards = () => document.querySelectorAll('a[href], a.applyDetailBtn[data-index]').length;
  for (let i = 0, n = cards(), still = 0; i < 220 && still < 3; i++) {
    const atEnd = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 4;
    window.scrollBy(0, atEnd ? -3 * window.innerHeight : Math.round(window.innerHeight * 0.6));
    await new Promise(r => setTimeout(r, 600));
    const m = cards();
    still = m > n ? 0 : atEnd ? still + 1 : still;
    n = m;
    panel.textContent = '공고 목록을 끝까지 불러오는 중… (링크 ' + m + '개) · v' + VERSION;
  }
  window.scrollTo(0, 0);
  const out = [], seen = new Set(), listed = new Set();
  const add = (url, title, el) => {
    title = clean(title);
    if (!url || seen.has(url) || title.length < 3 || title.length > 160) return;
    listed.add(url);
    const box = el.closest('li,tr,article,[class*=item],[class*=card]') || el;
    const text = clean(clean(box.innerText).replace(title, ' ')).slice(0, 120);
    if (!ROLE.test(title + ' ' + text)) return;
    seen.add(url);
    out.push([url, title, text]);
  };
  // NC Careers: cards carry the posting id instead of a link.
  document.querySelectorAll('a.applyDetailBtn[data-index]').forEach(a =>
    add(location.origin + '/apply/view/' + a.dataset.index + (a.dataset.regopid ? '?companyId=' + a.dataset.regopid : ''),
        (a.querySelector('.subject') || a).innerText, a));
  document.querySelectorAll('a[href]').forEach(a => {
    if (panel.contains(a)) return;
    let u;
    try { u = new URL(tidy(a.getAttribute('href'))); } catch (e) { return; }
    if (!/^https?:$/.test(u.protocol) || !POSTING.test(u.pathname + u.search)) return;
    add(u.href, titleOf(a, ['[class*=tit],[class*=subject]', 'h1,h2,h3,h4,h5', 'strong,b,[class*=name]']) || a.innerText, a);
  });
  if (!out.length && POSTING.test(location.pathname + location.search)) {
    // A single posting's own page.
    const h = titleOf(document, ['h1', '[class*=tit],[class*=subject]', 'h2']);
    const body = clean(document.body.innerText);
    const i = body.search(/경력|신입|마감|접수|기간/);
    out.push([tidy(location.href), (h || clean(document.title)).slice(0, 160), i < 0 ? '' : body.slice(i, i + 120)]);
  }
  const close = '<button type="button" style="float:right;border:0;background:none;font-size:18px;cursor:pointer" aria-label="닫기">×</button>';
  if (!out.length) {
    panel.innerHTML = close + '이 페이지에서 보낼 개발 직군 공고를 찾지 못했습니다. 공고 목록이나 공고 페이지에서 다시 눌러 주세요.';
    panel.querySelector('button').onclick = () => panel.remove();
    return;
  }
  const b64 = bytes => {
    let s = '';
    bytes.forEach(x => { s += String.fromCharCode(x); });
    return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  };
  const pack = async rows => {
    const json = JSON.stringify({ v: 1, page: location.origin + location.pathname, site: clean(document.title).slice(0, 80),
                                  at: new Date().toISOString(), p: rows });
    try {
      const z = new Blob([json]).stream().pipeThrough(new CompressionStream('deflate-raw'));
      return 'z:' + b64(new Uint8Array(await new Response(z).arrayBuffer()));
    } catch (e) {
      return 'b:' + b64(new TextEncoder().encode(json));
    }
  };
  const link = async (rows, part, parts) => 'https://github.com/' + REPO + '/issues/new?labels=' + LABEL +
    '&title=' + encodeURIComponent('Calendar capture: ' + location.hostname + ' (' + rows.length + ')' + (parts > 1 ? ' ' + part + '/' + parts : '')) +
    '&body=' + encodeURIComponent('calendar-capture v1 · ' + location.hostname + ' · ' + rows.length + '개 공고\n\n' + await pack(rows));
  let urls = [];
  for (let parts = 1; parts <= out.length; parts++) {
    const size = Math.ceil(out.length / parts);
    urls = [];
    for (let i = 0; i < out.length; i += size) urls.push(await link(out.slice(i, i + size), urls.length + 1, Math.ceil(out.length / size)));
    if (urls.every(u => u.length <= MAX_URL)) break;
  }
  let next = 0;
  const show = () => {
    panel.innerHTML = close + '<b>캘린더로 보내기</b> <small>v' + VERSION + '</small><br>목록에서 공고 ' + listed.size +
      '개를 읽었고, 그중 개발 직군 ' + out.length + '개를 찾았습니다.<br>' +
      (next < urls.length
        ? '<button type="button" id="' + ID + '-go" style="margin-top:8px;padding:6px 12px;border-radius:6px;border:1px solid #2a6;background:#2a6;color:#fff;cursor:pointer">GitHub 이슈 열기' +
          (urls.length > 1 ? ' (' + (next + 1) + '/' + urls.length + ')' : '') + '</button><br><small>열린 페이지에서 Submit new issue를 누르세요.</small>'
        : '모두 열었습니다. 각 페이지에서 Submit new issue를 누르세요.');
    panel.querySelector('button').onclick = () => panel.remove();
    const go = document.getElementById(ID + '-go');
    if (go) go.onclick = () => { window.open(urls[next], '_blank', 'noopener'); next++; show(); };
  };
  show();
})();
