# EPUB Image Extractor

Script Python để trích xuất ảnh từ file `.epub`.

## Tính năng

- Trích ảnh theo **thứ tự đọc** dựa trên spine trong OPF (nếu có thể).
- Tự thêm ảnh bìa nếu EPUB khai báo cover-image.
- Fallback: nếu không phân tích được spine thì trích toàn bộ ảnh trong EPUB.
- Hỗ trợ chạy cho:
  - **1 file EPUB**
  - **1 thư mục chứa nhiều file EPUB**
- Tạo file `_image_map.csv` để đối chiếu ảnh đã xuất.

## Yêu cầu

- Python 3.8+

## Cách dùng

### 1) Chạy với 1 file EPUB

```bash
python3 anh.py /path/to/book.epub -o out_images
```

### 2) Chạy với 1 thư mục chứa nhiều file EPUB

```bash
python3 anh.py /path/to/epub_folder -o out_all_books
```

Khi chạy theo folder:
- Script quét các file `.epub` trong thư mục đầu vào.
- Mỗi sách sẽ được xuất vào 1 thư mục con theo tên file:
  - `out_all_books/book_1/...`
  - `out_all_books/book_2/...`

## Tuỳ chọn

- `--keep-names`: giữ nguyên tên ảnh gốc trong EPUB.
- `--raw`: bỏ qua spine, trích toàn bộ ảnh theo natural sort.
- `--prefix PREFIX`: tiền tố tên file khi đánh số (mặc định rỗng).
- `--start N`: số bắt đầu khi đánh số ảnh (mặc định `1`).

Ví dụ:

```bash
python3 anh.py ./books -o ./output --prefix img_ --start 1
```

## Kết quả đầu ra

Mỗi thư mục output sẽ có:
- Các ảnh đã trích xuất (`0001.jpg`, `0002.png`, ... hoặc tên gốc nếu `--keep-names`)
- File `_image_map.csv` với cấu trúc:

```csv
index,saved_name,internal_path
1,0001.jpg,OPS/images/cover.jpg
2,0002.png,OPS/images/p1.png
```

## Lưu ý

- Nếu EPUB không chứa ảnh hợp lệ, script sẽ báo lỗi.
- Với chế độ folder, nếu một file EPUB lỗi thì script sẽ dừng tại file đó.
