import os, re, json, html as html_lib
from urllib.parse import urljoin, urlparse
from typing import List, Optional
import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl
from dotenv import load_dotenv
from fastapi.responses import FileResponse

load_dotenv()
app = FastAPI(title="MangaNovel AI Backend", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=[], allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])

def require_access_token(authorization: Optional[str] = Header(default=None)):
    expected = os.getenv("APP_ACCESS_TOKEN", "").strip()
    if not expected:
        raise HTTPException(503, "Máy chủ chưa cấu hình APP_ACCESS_TOKEN.")
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    import secrets
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(401, "Mã truy cập không đúng.")

@app.get("/")
def home():
    return FileResponse(os.path.join(os.path.dirname(__file__), "index.html"))

TIMEOUT = float(os.getenv("FETCH_TIMEOUT", "20"))
MAX_CHAPTERS = int(os.getenv("MAX_CHAPTERS", "300"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "45000"))

class ImportRequest(BaseModel):
    url: HttpUrl

class TranslateRequest(BaseModel):
    text: str
    target_language: str = "Vietnamese"
    style: str = "natural_novel"
    glossary: List[dict] = []
    context: str = ""

def safe_http_url(url: str):
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise HTTPException(400, "Chỉ hỗ trợ URL http/https.")
    # Prevent local/private network fetches (basic SSRF guard).
    host = p.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise HTTPException(400, "Không cho phép địa chỉ máy chủ nội bộ.")
    return url

async def fetch_page(url: str):
    safe_http_url(url)
    headers = {"User-Agent": "Mozilla/5.0 (compatible; MangaNovelAI/2.0; +user-requested-reader)"}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=TIMEOUT, headers=headers) as client:
            r = await client.get(url)
            r.raise_for_status()
            if len(r.content) > 8_000_000:
                raise HTTPException(413, "Trang quá lớn.")
            return r.text, str(r.url)
    except httpx.HTTPStatusError as e:
        raise HTTPException(e.response.status_code, f"Nguồn trả về HTTP {e.response.status_code}. Có thể cần đăng nhập hoặc không cho phép truy cập tự động.")
    except httpx.RequestError as e:
        raise HTTPException(502, f"Không truy cập được nguồn: {str(e)[:180]}")

def clean_text(soup):
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "aside"]):
        tag.decompose()
    candidates = []
    for selector in ["article", "[class*=chapter-content]", "[class*=content]", "[id*=content]", "main"]:
        candidates += soup.select(selector)
    node = max(candidates, key=lambda n: len(n.get_text(" ", strip=True)), default=soup.body or soup)
    text = node.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:MAX_TEXT_CHARS].strip()

def looks_like_chapter_link(a, href):
    label = a.get_text(" ", strip=True)
    if not label or len(label) > 100: return False
    patterns = ["chapter", "第", "章", "节", "卷", "正文"]
    return any(p.lower() in label.lower() for p in patterns) or bool(re.search(r"/\d{4,}", href))

@app.get("/api/health")
def health():
    return {"status":"ok", "version":"2.0", "translation_configured":bool(os.getenv("AI_API_KEY"))}

@app.post("/api/import-url", dependencies=[Depends(require_access_token)])
async def import_url(req: ImportRequest):
    url = str(req.url)
    raw, final_url = await fetch_page(url)
    soup = BeautifulSoup(raw, "html.parser")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "Truyện nhập từ URL")
    anchors = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = urljoin(final_url, a["href"])
        if urlparse(href).netloc != urlparse(final_url).netloc: continue
        if href in seen or href == final_url: continue
        if looks_like_chapter_link(a, href):
            seen.add(href); anchors.append((a.get_text(" ", strip=True) or f"Chương {len(anchors)+1}", href))
    # If page itself is a chapter page, use its visible content.
    page_text = clean_text(BeautifulSoup(raw, "html.parser"))
    if not anchors and len(page_text) > 500:
        return {"title":title, "chapters":[{"title":title, "url":final_url, "text":page_text}], "message":"Đã lấy được nội dung trang hiện tại. Chỉ nhập nội dung công khai mà máy chủ được phép truy cập."}
    if not anchors:
        return {"title":title, "chapters":[], "message":"Không tìm thấy danh sách chương công khai trong HTML. Trang có thể tải nội dung bằng JavaScript, yêu cầu đăng nhập hoặc chặn truy cập tự động. Hãy dùng TXT hoặc nhập nội dung được phép truy cập."}
    chapters = []
    for i, (chapter_title, chapter_url) in enumerate(anchors[:MAX_CHAPTERS]):
        try:
            chapter_raw, chapter_final = await fetch_page(chapter_url)
            chapter_text = clean_text(BeautifulSoup(chapter_raw, "html.parser"))
            if len(chapter_text) > 80:
                chapters.append({"title":chapter_title, "url":chapter_final, "text":chapter_text})
        except HTTPException:
            # Don't bypass protected pages; report only accessible chapters.
            continue
    return {"title":title, "chapters":chapters, "message":f"Đã nhập {len(chapters)} chương truy cập được. Chương bị giới hạn/đòi đăng nhập sẽ được bỏ qua."}

@app.post("/api/translate", dependencies=[Depends(require_access_token)])
async def translate(req: TranslateRequest):
    api_key = os.getenv("AI_API_KEY")
    endpoint = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("AI_MODEL", "gpt-4o-mini")
    if not api_key:
        raise HTTPException(503, "Chưa cấu hình AI_API_KEY trong file .env trên máy chủ.")
    if not req.text.strip():
        raise HTTPException(400, "Nội dung chương trống.")
    glossary = "\n".join(f"- {x.get('cn','')} = {x.get('vi','')}" for x in req.glossary if x.get("cn") and x.get("vi"))
    styles = {
        "natural_novel":"Dịch tự nhiên như tiểu thuyết Việt Nam, câu văn mượt mà, giữ sắc thái và nhịp kể.",
        "faithful":"Dịch sát nghĩa nguyên tác, không tự ý thêm tình tiết.",
        "literary":"Dịch văn học giàu cảm xúc nhưng không làm sai nội dung."
    }
    system = ("Bạn là biên dịch viên tiểu thuyết Trung-Việt chuyên nghiệp. "
              "Dịch đầy đủ, không tóm tắt, không bỏ đoạn. Giữ nguyên tên riêng nhất quán. "
              "Không tự thêm chú thích hoặc lời mở đầu. " + styles.get(req.style, styles["natural_novel"]))
    if glossary: system += "\nTừ điển bắt buộc:\n" + glossary
    if req.context: system += "\nNgữ cảnh chương trước để giữ mạch truyện (chỉ tham khảo, không dịch lại):\n" + req.context[-5000:]
    payload = {"model":model, "messages":[{"role":"system","content":system},{"role":"user","content":"Hãy dịch đoạn truyện sau sang tiếng Việt:\n\n"+req.text[:MAX_TEXT_CHARS]}], "temperature":0.25}
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            r = await client.post(endpoint+"/chat/completions", headers={"Authorization":f"Bearer {api_key}"}, json=payload)
            r.raise_for_status()
            data = r.json()
            translation = data["choices"][0]["message"]["content"].strip()
            return {"translation":translation, "model":model}
    except httpx.HTTPStatusError as e:
        detail = e.response.text[:500]
        raise HTTPException(502, f"Nhà cung cấp AI trả lỗi: {detail}")
    except Exception as e:
        raise HTTPException(502, f"Lỗi xử lý dịch: {str(e)[:200]}")
