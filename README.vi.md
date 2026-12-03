# CareerLens: AI Career Intelligence

*English: [README.md](README.md)*

Nền tảng hỗ trợ tìm việc IT, tập trung vào Việt Nam và châu Âu:

- **Tìm việc** bằng ngôn ngữ tự nhiên (tiếng Việt, Anh, Thụy Điển).
- **Hỏi số liệu** thị trường tuyển dụng, ví dụ "Top 10 skills".
- **Đối chiếu CV** với công việc và chỉ ra kỹ năng còn thiếu.
- **Theo dõi ứng tuyển**: lưu việc làm và chuyển trạng thái *đã lưu → đã nộp → phỏng vấn → offer / không đạt*.

Giao diện web **CareerLens** gom tất cả các tính năng trên.

![Tìm việc](.github/assets/search.png)

Stack: Python 3.12, FastAPI, PostgreSQL, Qdrant, LangGraph, ONNX MiniLM (chạy local), Docker Compose.

## Tính năng

| Tính năng | Cách hoạt động |
|---|---|
| **Nạp dữ liệu** | Nạp tin từ JobTech, Remotive và trang tuyển dụng của các công ty có văn phòng ở Việt Nam. Trích kỹ năng kèm bằng chứng, có phân loại bắt buộc / ưu tiên / phủ định. Trích thêm seniority, số năm kinh nghiệm, lương và hạn nộp. |
| **Tìm kiếm** | Mặc định **hybrid**: kết hợp từ khóa (BM25) với tìm theo nghĩa (embeddings), trọng số 2 : 1. Nếu vector index chưa sẵn sàng thì tự quay về BM25. |
| **Hỏi dữ liệu** (`/ask`) | Định tuyến câu hỏi sang tìm việc, thống kê hoặc yêu cầu hỏi lại cho rõ. Câu hỏi phổ biến chạy theo mẫu có sẵn, không cần model. SQL do model viết phải qua allowlist và chạy bằng tài khoản chỉ đọc. |
| **Đối chiếu CV** | Upload CV dạng PDF có text. Trích kỹ năng, tìm việc phù hợp, chỉ ra kỹ năng job cần mà chưa thấy trong CV. Chạy hoàn toàn local, không lưu file PDF, profile tự hết hạn sau 1 giờ. |
| **Tài khoản** | Đăng ký, đăng nhập bằng email và mật khẩu, lưu tối đa 500 việc làm, mỗi việc có trạng thái ứng tuyển. Mật khẩu băm bằng scrypt, phiên đăng nhập là cookie HttpOnly. |
| **Vận hành** | Password gate, quota theo client, cấu hình production (Compose + Caddy), backup và restore. Chưa deploy public. |

## Kiến trúc

```
                 ┌──────────────── FastAPI (app/main.py) ────────────────┐
 Browser / curl ─▶ middleware: host check → rate limit → demo login     │
                 │        │                                              │
                 │   api/routes  (parse request, map lỗi → HTTP code)    │
                 │        │ Depends(api/deps)                            │
                 │   services    (business logic: search, ask, cv, ...)  │
                 │      │                    │                           │
                 │ repositories (SQL)   integrations (Qdrant, LLM, ONNX) │
                 └──────┼────────────────────┼───────────────────────────┘
                   PostgreSQL             Qdrant / model API
```

Mỗi tầng chỉ gọi xuống tầng dưới, không gọi ngược lên.

| Thư mục | Vai trò |
|---|---|
| `app/api/` | Router mỏng và `deps.py`, nơi duy nhất lấy settings, DB session và service |
| `app/schemas/` | Pydantic model cho request và response |
| `app/services/` | Business logic: `search/`, `ask/` (LangGraph agent), `cv/`, `accounts`, `jobs`, `translation/` |
| `app/repositories/` | Truy vấn SQLAlchemy và quota. Mọi truy vấn job đều đi qua bộ lọc phạm vi nguồn |
| `app/integrations/` | Client bên ngoài: Qdrant, ONNX embeddings, LLM runtime |
| `app/ingestion/` | Pipeline nạp dữ liệu: nguồn → chuẩn hóa → trích kỹ năng và facts → lưu |
| `app/core/` | Config, middleware bảo mật, container khởi tạo service |
| `app/cli/` | CLI cho người vận hành: `python -m app.cli <group> <command>` |

## Chạy nhanh

Cần Docker Desktop (hoặc Docker Engine) và Docker Compose v2.

```bash
git clone https://github.com/bachthao4321/ai-career-intelligence.git
cd ai-career-intelligence
cp .env.example .env
docker compose up --build --wait --wait-timeout 120
```

- Giao diện: <http://localhost:8000/>
- API docs: <http://localhost:8000/docs>
- Kiểm tra trạng thái: `curl localhost:8000/ready`

Dừng bằng `docker compose down`. Dữ liệu vẫn được giữ lại.

## Nạp dữ liệu

Checkout mới chưa có tin tuyển dụng nào. Có thể thử bằng dữ liệu giả lập, hoặc lấy dữ liệu thật từ JobTech:

```bash
uv sync --frozen

# Dữ liệu giả lập
uv run --frozen python -m app.cli ingest import examples/jobs.synthetic.json

# Dữ liệu thật từ JobTech: fetch in ra đường dẫn snapshot để import
uv run --frozen python -m app.cli ingest fetch jobtech --limit 150
uv run --frozen python -m app.cli ingest import data/raw/jobtech-YYYY-MM-DD.json

# Trang tuyển dụng của các công ty có văn phòng ở Việt Nam
uv run --frozen python -m app.cli ingest fetch employers

# Bổ sung thông tin (seniority, lương...) cho các tin đã nhập trước đó
uv run --frozen python -m app.cli ingest enrich
```

### Tự động cập nhật tin tuyển dụng

Service `refresher` tự lấy tin từ các nguồn công khai (JobTech, Remotive, trang tuyển dụng công ty), nạp phần thay đổi và cập nhật index. Service này chỉ chạy khi bật profile `refresh`, để CI không gọi ra nguồn bên ngoài:

```bash
docker compose --profile refresh up -d                              # mặc định 6 giờ một lần
REFRESH_EVERY_SECONDS=3600 docker compose --profile refresh up -d   # mỗi giờ (tối thiểu 900 giây)
docker compose logs -f refresher                                    # mỗi chu kỳ in một báo cáo JSON
uv run --frozen python -m app.cli ingest refresh                    # chạy một lần, không cần container
```

API đọc database ở mỗi request, nên tin mới hiện ngay khi chu kỳ chạy xong. Một nguồn lỗi không làm dừng các nguồn khác. Nguồn chỉ dùng cho nghiên cứu cá nhân không bao giờ được lấy tự động.

Search theo nghĩa (dense hoặc hybrid) cần tải model và tạo index:

```bash
uv run --frozen python -m app.cli search download-model
uv run --frozen python -m app.cli search index
```

## Ví dụ API

```bash
# Tìm việc
curl --json '{"query":"backend Python","top_k":5}' localhost:8000/search

# Hỏi dữ liệu
curl --json '{"question":"Có bao nhiêu tin nhắc đến Python?"}' localhost:8000/ask

# Upload CV: kết quả trả về access_token để gọi tiếp /cv/{id}/matches
curl -H 'Content-Type: application/pdf' --data-binary @my-cv.pdf localhost:8000/cv
```

## Phát triển

```bash
uv run --frozen ruff check . && uv run --frozen mypy
uv run --frozen pytest -m 'not integration'
RUN_INTEGRATION=1 uv run --frozen pytest -m integration   # cần stack Docker đang chạy
```

Integration test chỉ ghi vào schema tạm, nhưng đừng chạy với database production. CI chạy toàn bộ các bước trên mà không cần API key.

## Đánh giá chất lượng tìm kiếm

Bộ đánh giá gồm 30 câu truy vấn bằng tiếng Anh, tiếng Thụy Điển và tiếng Việt ([`eval/retrieval/queries.tsv`](eval/retrieval/queries.tsv)), chạy trên cả ba chế độ. Top 10 kết quả của mỗi chế độ được gộp lại và chấm điểm 0–2, tổng cộng 579 nhãn ([`eval/retrieval/qrels.json`](eval/retrieval/qrels.json)). Dữ liệu: 2.208 tin, ngày 01/12/2026.

| Chế độ | nDCG@10 | MRR@10 | Recall@10 |
|---|---|---|---|
| BM25 | 0.701 | 0.900 | 0.558 |
| Dense (MiniLM đa ngôn ngữ) | 0.672 | 0.833 | 0.561 |
| **Hybrid (RRF có trọng số)** | **0.755** | **0.917** | **0.601** |

Hybrid cao hơn BM25 7,8% và cao hơn dense 12,4% về nDCG@10. Có hai lưu ý:

- AI chấm nhãn dựa trên tiêu đề, sau đó tác giả duyệt lại. Vì chỉ có một người duyệt, nên dùng bộ nhãn làm mốc để phát hiện chất lượng giảm sút, chưa phải benchmark nhiều người chấm.
- Truy vấn tiếng Việt là điểm yếu. BM25 khớp các từ tiếng Việt thông dụng có trong tin tuyển dụng tiếng Việt, nên hybrid được 0 điểm ở 2/4 câu tiếng Việt, trong khi dense dùng riêng cho kết quả tốt hơn.

```bash
uv run --frozen python -m app.cli search evaluate eval/retrieval/qrels.json --per-query
```

## Lưu ý quan trọng

- **Dữ liệu chỉ nằm trên máy local**, không có trong Git. Snapshot local có khoảng 870 tin còn mở: khoảng 540 tin Thụy Điển (JobTech) và 320 tin Việt Nam. Dữ liệu này chưa đại diện cho toàn bộ thị trường Việt Nam.
- **Nguồn chỉ dùng cho nghiên cứu cá nhân** (điều khoản không cho phép phân phối lại) bị ẩn khi chạy ngoài môi trường local và không bao giờ gửi tới model bên ngoài.
- **Chất lượng search** được đo trên 30 câu truy vấn. Nhãn do AI chấm và một người duyệt lại (xem mục Đánh giá chất lượng tìm kiếm).
- **Kỹ năng** là những gì được nhắc trong tin. Kỹ năng không xuất hiện trong CV không có nghĩa là ứng viên không biết. Điểm match chỉ là heuristic, không phải xác suất được tuyển.
- Các con số trong mô tả dự án ban đầu (1.081 jobs, 323 tests...) chỉ là mốc tham chiếu, **không phải** kết quả của repo này. Chỉ đưa thành tích vào CV khi có dữ liệu và artifact chứng minh.
