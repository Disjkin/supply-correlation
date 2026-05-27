启动：
cd query-splitter
python main.py
打开浏览器访问 http://localhost:8000，就可以看到界面了：
单条测试 — 输入 query 直接看拆分结果
批量处理 — 上传 JSONL → 并发调用 API 拆分 → 自动下载结果 JSONL
