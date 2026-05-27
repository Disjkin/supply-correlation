<<<<<<< HEAD
# Supply Correlation · Query Splitter

利用 LLM API 将用户 query 中的主体、地址、时间、客观条件拆分为结构化字段，支持单条测试和 JSONL 批量并发处理。

## 项目结构

```
supply-correlation/
├── main.py                 # 启动入口
├── requirements.txt        # Python 依赖
├── .env.example            # 配置模板（复制为 .env 使用）
├── .gitignore
├── src/
│   ├── app.py              # FastAPI 后端 + 前端页面路由
│   ├── config.py           # 环境变量配置读取
│   ├── schemas.py          # 数据结构定义
│   ├── splitter.py         # LLM 拆分 prompt + 响应解析
│   ├── batch.py            # 异步并发批处理引擎
│   └── templates/
│       └── index.html      # 前端页面
├── uploads/                # 上传文件临时目录（自动创建）
└── results/                # 批跑结果输出目录（自动创建）
```

## 环境要求

- Python >= 3.10
- pip

## 安装 & 运行

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

如果下载慢，可指定国内镜像源：

```bash
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

### 2. 配置 API

将 `.env.example` 复制为 `.env` 并填写你的 API 信息：

```bash
cp .env.example .env
```

修改 `.env` 文件：

```
API_BASE_URL=https://api.deepseek.com
API_KEY=sk-你的API密钥
API_MODEL=deepseek-chat
MAX_CONCURRENCY=10
```

支持任意兼容 OpenAI 格式的 API（DeepSeek、OpenAI、通义千问等）。

### 3. 启动服务

```bash
python main.py
```

启动后打开浏览器访问 **http://localhost:8000**

## 使用方法

### 单条测试

在页面输入框中输入一条 query，点击「拆分」即可看到结构化结果。

示例输入：

```
明天下午3点去朝阳区望京SOHO接客户张总，记得带合同
```

返回结果：

| 字段 | 值 |
|------|-----|
| 主体 | 张总 |
| 地址 | 朝阳区望京SOHO |
| 时间 | 明天下午3点 |
| 客观条件 | 带合同 |

### 批量处理

1. 准备 JSONL 文件，每行格式：

```jsonl
{"id": "001", "query": "明天下午3点去朝阳区望京SOHO接客户张总，记得带合同"}
{"id": "002", "query": "本周五上午10点到上海浦东新区陆家嘴金融中心参加项目会议"}
```

2. 在页面选择文件，点击「开始批跑」
3. 处理完成后自动下载结果 JSONL 文件

### API 调用

**POST /split/single** — 单条拆分

```bash
curl -X POST http://localhost:8000/split/single \
  -d "query=明天下午3点去朝阳区望京SOHO接客户张总"
```

**POST /split/batch** — 批量处理（上传文件）

```bash
curl -X POST http://localhost:8000/split/batch \
  -F "file=@input.jsonl"
```

## 许可证

MIT
