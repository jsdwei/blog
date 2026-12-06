import re
import shutil
import argparse
from pathlib import Path
from datetime import datetime
from urllib.parse import quote
import yaml

from markdown_it import MarkdownIt
from mdit_py_plugins.front_matter import front_matter_plugin
from mdit_py_plugins.anchors import anchors_plugin

# 基础路径配置
SRC = Path(".")
DST = Path("out")

# 定义图片后缀，用于判断 Obsidian 嵌入语法是否为图片
IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".svg"}

# 初始化 Markdown 解析器
md_parser = (
    MarkdownIt("commonmark", {"html": True, "linkify": True})
    .use(front_matter_plugin)
    .use(anchors_plugin)
    .enable("table")
    .enable("strikethrough")
)

# Obsidian 双链正则：匹配 ![[...]] 或 [[...]]
wiki_re = re.compile(r'(!?)\[\[(.*?)\]\]')

def fix_url_path(target: str) -> str:
    """处理 URL 编码，保留中文路径可读性，但确保 HTML 属性中安全"""
    if target.startswith(("http://", "https://", "mailto:", "#", "/")):
        return target
    parts = Path(target).as_posix().split('/')
    return "/".join(quote(p) for p in parts)

def format_date_only(date_val) -> str:
    """从各种格式的日期中提取 YYYY-MM-DD"""
    s = str(date_val).strip()
    m = re.search(r'(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?', s)
    if m:
        return f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}"
    try:
        dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
        return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
    return s.split()[0]

def extract_front_matter(md_text: str):
    """提取并剥离 YAML Front Matter"""
    pattern = r'^---\s*\n(.*?)\n---\s*\n'
    match = re.match(pattern, md_text, re.DOTALL)
    if match:
        fm_text = match.group(1)
        try:
            fm_data = yaml.safe_load(fm_text)
            if not isinstance(fm_data, dict):
                fm_data = {}
        except Exception:
            fm_data = {}
        content = md_text[match.end():]
        return content, fm_data
    return md_text, {}

def process_obsidian_links(md_text: str, rename_map: dict) -> str:
    """将 Obsidian 双链转为标准 Markdown 语法，并应用重命名映射"""
    def repl_wiki(m):
        is_embed = bool(m.group(1))
        raw = m.group(2).strip()
        
        if '|' in raw:
            raw_path, _ = raw.split('|', 1)
        else:
            raw_path = raw
            
        if '#' in raw_path:
            file_part, anchor = raw_path.split('#', 1)
            anchor_suffix = f"#{anchor}"
        else:
            file_part, anchor_suffix = raw_path, ""
            
        new_name = None
        if file_part in rename_map:
            new_name = rename_map[file_part]
        else:
            fname = Path(file_part).name
            for k, v in rename_map.items():
                if Path(k).name == fname:
                    new_name = v
                    break
            if not new_name:
                new_name = Path(file_part).name
                
        safe_url = fix_url_path(new_name) + anchor_suffix
        display_text = new_name + anchor_suffix
        
        ext = Path(new_name).suffix.lower()
        is_image = is_embed and (ext in IMG_EXTS)
        
        if is_image:
            return f'![{display_text}]({safe_url})'
        else:
            return f'[{display_text}]({safe_url})'

    return wiki_re.sub(repl_wiki, md_text)

def process_markdown_folder(folder: Path, full_build: bool):
    md_list = list(folder.glob("*.md"))
    if not md_list:
        return None
    
    md = next((f for f in md_list if f.name.lower() == "index.md"), md_list[0])
    article_name = folder.name
    
    dst_article = DST / article_name
    html_filename = md.stem + ".html"
    html_out = dst_article / html_filename

    # --- 1. 先读取并解析 Front Matter，无论是否跳过都需要它来构建首页索引 ---
    md_text = md.read_text(encoding="utf-8")
    md_text, fm_data = extract_front_matter(md_text)
    
    date_str = ""
    for key in ["modified", "created", "date"]:
        if key in fm_data and fm_data[key]:
            date_str = format_date_only(fm_data[key])
            break
    if not date_str:
        mtime_ts = md.stat().st_mtime
        date_str = datetime.fromtimestamp(mtime_ts).strftime("%Y-%m-%d")

    rel_url = f"{quote(article_name)}/{quote(html_filename)}"
    meta = {
        "title": article_name,
        "rel_url": rel_url,
        "mdate": date_str
    }

    # --- 2. 增量构建判断：如果文件存在且未强制全量，则跳过 ---
    if not full_build and html_out.exists():
        print(f"⏭️ 跳过已存在：{article_name}")
        return meta

    print(f"🔨 构建：{article_name} (使用 {md.name})")
    dst_article.mkdir(parents=True, exist_ok=True)
    
    # --- 3. 处理附件平铺与重名冲突 ---
    all_files = [
        f for f in folder.rglob("*") 
        if f.is_file() 
        and f.suffix.lower() != ".md"
        and not f.name.startswith(".")
        and not f.name.endswith("~")
    ]
    used_names = set()
    rename_map = {}

    for src_file in all_files:
        rel_path = src_file.relative_to(folder).as_posix()
        original_name = src_file.name
        new_name = original_name
        
        if new_name in used_names:
            stem = src_file.stem
            ext = src_file.suffix
            i = 1
            while f"{stem}_{i}{ext}" in used_names:
                i += 1
            new_name = f"{stem}_{i}{ext}"
            print(f"  ⚠️ 附件重名冲突：{rel_path} 已重命名为 {new_name}")
            
        used_names.add(new_name)
        rename_map[rel_path] = new_name
        # 即使目标已存在也会被覆盖，这是全量构建的预期行为
        shutil.copy2(src_file, dst_article / new_name)

    # ================= 核心修复：保护代码块不被误伤 =================
    code_blocks = []
    def stash_code(m):
        code_blocks.append(m.group(0))
        return f"\x00CODEBLOCK{len(code_blocks)-1}\x00"
    md_text = re.sub(r'^```[^\n]*\n.*?^```', stash_code, md_text, flags=re.DOTALL | re.MULTILINE)

    inline_codes = []
    def stash_inline(m):
        inline_codes.append(m.group(0))
        return f"\x00INLINECODE{len(inline_codes)-1}\x00"
    md_text = re.sub(r'`[^`\n]+`', stash_inline, md_text)

    md_text = process_obsidian_links(md_text, rename_map)

    def unstash_inline(m):
        return inline_codes[int(m.group(1))]
    md_text = re.sub(r'\x00INLINECODE(\d+)\x00', unstash_inline, md_text)

    def unstash_code(m):
        return code_blocks[int(m.group(1))]
    md_text = re.sub(r'\x00CODEBLOCK(\d+)\x00', unstash_code, md_text)
    # ================================================================

    body_html = md_parser.render(md_text)

    header = f'<h1 class="article-title">{article_name}</h1>\n'
    if date_str:
        header += f'<div class="article-meta-date">📅 最后更新：{date_str}</div>\n'
    full_body = header + body_html

    page = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{article_name}</title>
{PAGE_HEAD}
</head>
<body>
<div class="container">
{full_body}
</div>
</body>
</html>
'''
    html_out.write_text(page, encoding="utf-8")
    return meta

def process_raw_html_folder(folder: Path, full_build: bool):
    html_list = list(folder.glob("*.html"))
    if not html_list:
        return None
    html_file = next((f for f in html_list if f.name.lower() == "index.html"), html_list[0])
    article_name = folder.name
    dst_folder = DST / article_name
    dst_html_file = dst_folder / html_file.name

    mtime_ts = html_file.stat().st_mtime
    date_str = datetime.fromtimestamp(mtime_ts).strftime("%Y-%m-%d")
    rel_url = f"{quote(article_name)}/{quote(html_file.name)}"
    meta = {
        "title": article_name,
        "rel_url": rel_url,
        "mdate": date_str
    }

    # 增量判断
    if not full_build and dst_html_file.exists():
        print(f"⏭️ 跳过已存在：{article_name}")
        return meta

    print(f"📄 直接复制：{article_name} (使用 {html_file.name})")
    dst_folder.mkdir(parents=True, exist_ok=True)
    
    for f in folder.rglob("*"):
        if f.is_file() and not f.name.startswith(".") and not f.name.endswith("~"):
            shutil.copy2(f, dst_folder / f.name)
            
    return meta

# --- 前端模板部分 ---

PAGE_HEAD = r'''
<style>
  :root {
    --text: #1f2328;
    --muted: #59636e;
    --bg: #ffffff;
    --code-bg: #f6f8fa;
    --border: #d0d7de;
    --accent: #0969da;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 0;
    font-family: -apple-system, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
    color: var(--text);
    background: var(--bg);
    line-height: 1.75;
  }
  .container {
    max-width: 900px;
    margin: 0 auto;
    padding: 0 20px 60px;
  }
  @media (max-width: 640px) {
    .container { padding: 0 14px 40px; font-size: 15px; }
  }
  h1.article-title {
    font-size: 1.8em;
    font-weight: 800;
    margin-top: 1em;
    margin-bottom: 0.2em;
    word-wrap: break-word;
  }
  h2, h3, h4, h5 { line-height: 1.35; margin-top: 1.8em; word-wrap: break-word; }
  h2 { font-size: 1.5em; border-bottom: 1px solid var(--border); padding-bottom: .3em; }
  h3 { font-size: 1.3em; }
  a { color: var(--accent); text-decoration: none; word-break: break-all; }
  a:hover { text-decoration: underline; }
  img { max-width: 100%; height: auto; border-radius: 8px; margin: 12px 0; display: block; }
  p { margin: 1em 0; word-wrap: break-word; }
  ul, ol { margin: 1em 0; padding-left: 2em; }
  li { margin: 0.3em 0; }
  
  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    background: var(--code-bg);
    padding: 0.15em 0.35em;
    border-radius: 4px;
    font-size: 0.9em;
    word-break: break-all;
  }
  
  .article-meta-date {
    color: var(--muted);
    font-size: 0.92em;
    margin-bottom: 2em;
  }
  hr { border: none; border-top: 1px solid var(--border); margin: 1.6em 0; }
  
  .code-wrapper {
    position: relative;
    margin: 1.2em 0;
    max-width: 100%;
  }
  
  pre {
    background: var(--code-bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 16px;
    margin: 0; 
    max-width: 100%;
    overflow-x: auto;
    box-sizing: border-box;
    font-size: 13.5px;
    line-height: 1.6;
    tab-size: 4;
  }
  
  pre code {
    display: block;
    background: none;
    padding: 0;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
    letter-spacing: 0;
    white-space: pre;
    word-break: normal;
    overflow-wrap: normal;
  }
  
  @media (max-width: 640px) {
    pre { padding: 10px 12px; font-size: 12.5px; }
  }
  
  .copy-btn {
    position: absolute;
    top: 8px;
    right: 8px;
    font-size: 12px;
    color: var(--muted);
    background: #fff;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 4px 8px;
    cursor: pointer;
    z-index: 10;
    transition: all 0.2s;
    user-select: none;
  }
  .copy-btn:hover { color: var(--accent); border-color: var(--accent); }
  
  table { border-collapse: collapse; width: 100%; margin: 1em 0; overflow-x: auto; display: block; }
  th, td { border: 1px solid var(--border); padding: 6px 12px; text-align: left; }
  th { background: var(--code-bg); }
</style>
<script>
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('pre').forEach(function (pre) {
    var code = pre.querySelector('code');
    if (!code) return;
    
    var wrapper = document.createElement('div');
    wrapper.className = 'code-wrapper';
    pre.parentNode.insertBefore(wrapper, pre);
    wrapper.appendChild(pre);
    
    var btn = document.createElement('button');
    btn.className = 'copy-btn';
    btn.textContent = '复制';
    wrapper.appendChild(btn);
    
    btn.addEventListener('click', function () {
      var text = code.innerText;
      function done() {
        btn.textContent = '已复制';
        btn.style.color = '#0969da';
        setTimeout(function(){ btn.textContent = '复制'; btn.style.color = ''; }, 1500);
      }
      
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(done, fallback);
      } else {
        fallback();
      }
      
      function fallback() {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.style.position = 'absolute';
        ta.style.left = '-9999px';
        document.body.appendChild(ta);
        ta.select();
        try { document.execCommand('copy'); } catch (e) { console.error(e); }
        document.body.removeChild(ta);
        done();
      }
    });
  });
});
</script>
'''

INDEX_TPL = '''
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>文章列表</title>
<style>
:root{--text:#1f2328;--muted:#59636e;--border:#d0d7de;--accent:#0969da;}
*{box-sizing:border-box;margin:0;padding:0;}
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#f7f8fa;color:var(--text);padding:32px 14px;line-height:1.65;}
.container{max-width:860px;margin:0 auto;}
h1{text-align:center;margin-bottom:28px;font-size:2rem;}
.card{background:#fff;border-radius:12px;border:1px solid var(--border);padding:20px 22px;margin-bottom:14px;transition:box-shadow 0.2s;}
.card:hover{box-shadow:0 4px 12px rgba(0,0,0,0.05);}
.card a{display:block;text-decoration:none;color:inherit;}
.card-title{font-size:1.2rem;font-weight:600;color:#111;margin-bottom:6px;word-wrap:break-word;}
.card-date{font-size:0.86rem;color:var(--muted);}
@media(max-width:640px){
  body{padding:20px 12px;}
  h1{font-size:1.6rem;margin-bottom:20px;}
  .card{padding:16px 18px;}
  .card-title{font-size:1.1rem;}
}
</style>
</head>
<body>
<div class="container">
<h1>文章列表</h1>
{card_items}
</div>
</body>
</html>
'''

def main():
    parser = argparse.ArgumentParser(description="将 Markdown 构建为静态 HTML")
    parser.add_argument("--full", action="store_true", help="强制全量构建，忽略已有输出文件")
    args = parser.parse_args()

    # 这里不再执行 shutil.rmtree(DST)，完全遵循你的意愿
    DST.mkdir(exist_ok=True)
    
    articles = []
    for item in SRC.iterdir():
        # 跳过非目录、隐藏目录、以及输出目录本身
        if not item.is_dir() or item.name.startswith(".") or item.resolve() == DST.resolve():
            continue
            
        md_files = list(item.glob("*.md"))
        if md_files:
            res = process_markdown_folder(item, args.full)
        else:
            res = process_raw_html_folder(item, args.full)
            
        if res:
            articles.append(res)

    articles.sort(key=lambda x: x["mdate"], reverse=True)
    
    cards = []
    for it in articles:
        cards.append(f'''
<div class="card">
<a href="{it["rel_url"]}">
<div class="card-title">{it["title"]}</div>
<div class="card-date">📅 {it["mdate"]}</div>
</a>
</div>''')
        
    index_html = INDEX_TPL.replace("{card_items}", "\n".join(cards))
    (DST / "index.html").write_text(index_html, encoding="utf-8")

    for fname in ("CNAME", ".nojekyll"):
        src = Path(fname)
        if src.exists():
            shutil.copy2(src, DST / fname)

    print("\n✅ 构建完成，输出目录：out")

if __name__ == "__main__":
    main()