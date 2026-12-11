"""Build site/capture.html (the install page) from tools/capture_bookmarklet.js.

Run after editing the bookmarklet:  python tools/build_capture_page.py
A test checks the page still matches the source.
"""
from __future__ import annotations

import html
import re
from urllib.parse import quote
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def bookmarklet_code(src: str) -> str:
    """The bookmarklet body: comments and indentation removed, one line."""
    src = re.sub(r'/\*.*?\*/', '', src, flags=re.S)
    lines = []
    for line in src.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith('//'):
            continue
        lines.append(stripped)
    return ' '.join(lines)


def build() -> str:
    code = bookmarklet_code((ROOT / 'tools' / 'capture_bookmarklet.js').read_text('utf-8'))
    # A javascript: link is percent-decoded before it runs; encoding it keeps
    # characters such as # and % from being read as part of the URL.
    href = html.escape('javascript:' + quote(code, safe="()[]{};,:=/!*'?+$@<>|^"), quote=True)
    return f'''<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>캘린더로 보내기 버튼</title>
<link rel="stylesheet" href="style.css">
</head>
<body><main>
<header><div><p class="eyebrow">PERSONAL JOB MONITOR</p><h1>캘린더로 보내기 버튼</h1>
<p class="lede">넥슨 · NC · 네오플 · 그라비티처럼 자동 수집이 막힌 채용 사이트를 직접 열었을 때, 보고 있는 공고를 한 번에 캘린더로 보냅니다.</p></div>
<a class="button" href="index.html">대시보드</a></header>
<section>
<h2>1. 설치 (한 번만)</h2>
<p>아래 버튼을 브라우저 <strong>북마크 바로 끌어다 놓으세요</strong>. (Safari: 보기 → 즐겨찾기 막대 보기 / Chrome: Cmd+Shift+B)</p>
<p><a class="button" id="bookmarklet" href="{href}">캘린더로 보내기</a></p>
<p id="drag-hint" hidden><strong>여기서 누르는 버튼이 아닙니다.</strong> 이 버튼을 마우스로 잡아 브라우저 상단의 북마크 바로 끌어다 놓으세요. 그다음 채용 사이트의 공고 목록에서 북마크 바의 캘린더로 보내기를 누르면 됩니다.</p>
<h2>2. 사용 (일주일에 한 번 정도)</h2>
<ol>
<li>이 브라우저에서 GitHub에 로그인되어 있는지 확인합니다(이슈를 내 계정으로 제출합니다).</li>
<li>채용 사이트의 공고 목록을 엽니다: <a href="https://careers.nexon.com/recruit">넥슨</a> · <a href="https://careers.ncsoft.com/apply/list">NC</a> · <a href="https://www.neople.co.kr/recruit">네오플</a> · <a href="https://www.gravity.co.kr/ko/recruit/jobopening/list">그라비티</a>. 보안 확인 화면이 나오면 직접 통과합니다.</li>
<li>북마크 바의 <strong>캘린더로 보내기</strong>를 누릅니다. 목록을 끝까지 불러온 뒤 오른쪽 위에 작은 창이 뜹니다.</li>
<li><strong>GitHub 이슈 열기</strong>를 누르고, 열린 페이지에서 <strong>Submit new issue</strong>를 누르면 끝입니다. 공고가 많으면 버튼이 1/2, 2/2처럼 나뉩니다.</li>
</ol>
<p>목록에서 공고 카드를 찾지 못하는 사이트라면 공고 하나를 열고 그 페이지에서 눌러도 됩니다.
이슈가 제출되면 바로 수집이 실행되어(보통 10~20분) 개발 직군·게임사·경력 조건에 맞는 공고가 캘린더에 추가되고, 결과가 이슈 댓글로 남은 뒤 이슈가 자동으로 닫힙니다.</p>
<h2>무엇을 보내나요</h2>
<p>보고 있는 페이지에 보이는 공고의 링크, 제목, 카드에 적힌 짧은 정보(회사, 신입/경력, 접수 기간)만 보냅니다. 이슈는 공개 저장소에 올라가므로 공개된 공고 정보만 담깁니다. 로그인 정보나 쿠키, 사이트 내부 API는 사용하지 않으며, Submit을 누르기 전에는 아무것도 전송되지 않습니다.
카드에 마감일이 있으면 그날까지 표시됩니다. 마감일이 없는 공고는 보낸 날로부터 10일이 지나면 "재확인" 표시가 붙고 30일이 지나면 사라지므로, 일주일에 한 번쯤 다시 보내 주세요.</p>
</section>
</main>
<script>
// The button is for dragging to the bookmarks bar; a click here only shows how.
document.getElementById('bookmarklet').addEventListener('click', function (e) {{
  e.preventDefault();
  document.getElementById('drag-hint').hidden = false;
}});
</script>
</body>
</html>
'''


def main() -> None:
    (ROOT / 'site' / 'capture.html').write_text(build(), 'utf-8')


if __name__ == '__main__':
    main()
