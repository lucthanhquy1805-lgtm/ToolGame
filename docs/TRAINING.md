# Huấn luyện / tinh chỉnh YOLOX-tiny cho bãi săn mới (PLAN 0.8, 4.2)

Mục tiêu: model nhận được quái của từng bãi (bắt đầu từ 오염된 축복의 땅, nơi model hiện có trả
**0 detection / 133 khung**). Mục 1–5: đường đi dữ liệu chung. **Mục 6: bãi orc đã train thử được trên
máy dev (24/11) — lệnh chạy lại + kết quả.**

```
máy game                               máy dev
────────                               ───────
ghi dữ liệu (records/…)  ──zip──▶  analyze_records.py  →  label_tool.py  →  eval_detection.py
                                                                         →  export_dataset.py → YOLOX train → ONNX → model/
```

## 1. Thu dữ liệu trên máy game (xem thêm deploy/HUONG_DAN.txt)

Trước khi ghi: chọn cửa sổ game, **đăng ký con trỏ** (kiếm = tấn công, thêm cả cung nếu có; thánh giá = xác).
Nhãn tự động chỉ có khi con trỏ đã đăng ký; con trỏ chưa đăng ký vẫn được ghi mã `hash` để phân tích sau.

| Cách ghi | Chuột | Nhãn quái tự động | Dùng khi |
|---|---|---|---|
| Chế độ 1 "관찰만 기록" + "모델 사용 안 함" | người chơi | vị trí chuột khi con trỏ là kiếm/cung | người tự săn, máy nhẹ |
| Chế độ 2 "사냥 중 기록" | bot | các điểm bot rê ra kiếm | đo model đang có |
| Chế độ 2 + "격자 커서 스캔" | bot (không bấm) | quét lưới quanh nhân vật khi model trả 0 | bãi an toàn, model không nhận quái |

Mỗi bản ghi: chọn đúng **"실제 사냥터"** (bãi thực tế) — tên này nằm trong `meta.json` và từng dòng
`frames.jsonl`, độc lập với model đang chọn. Ghi cả ngày và đêm (`night` = độ sáng trung bình < 45).

Khung đặc biệt ngoài nhịp 3 giây (chế độ 1): `event: "corpse"` khi con trỏ chuyển sang thánh giá,
`event: "hp0"` mỗi giây khi HUD đọc HP = 0 (để chụp được cửa sổ hồi sinh).

## 2. Đọc và gán nhãn trên máy dev

```bash
python tests/analyze_records.py records_game/<A>.zip records_game/<B>.zip   # số liệu + labels.json (nhãn con trỏ)
python tests/label_tool.py records_game/<A>                                 # gán nốt bằng tay
python tests/eval_detection.py --labels records_game/<A>/labels.json --images records_game/<A>
```

`labels.json` (mỗi ảnh):

```json
"f_00012.jpg": {"night": false, "map": "오염된 축복의 땅",
                "monster": [[812, 233]], "boxes": [[790, 197, 834, 269]], "ignore": [], "todo": false}
```

- `monster` = tâm quái, là thứ `eval_detection.py` chấm (khớp trong 60 px).
- `boxes` = khung `[x0, y0, x1, y1, lớp]` theo pixel của ảnh gốc, dùng để train.
- `todo: false` chỉ khi đã xem hết khung (cả khung không có quái cũng bấm Enter).
- Chấm điểm phải để **riêng vài bản ghi không dùng để train** (theo ngày/bãi), nếu không recall sẽ ảo.

label_tool — chọn lớp TRƯỚC khi vẽ (hiện trên thanh trên cùng):
`1` = quái (xanh lá), `2` = xác quái (cam), `3` = người chơi / NPC (xanh dương).
Kéo chuột trái = khung; bấm trái = khung mặc định của lớp quanh điểm bấm (quái 44×72, xác 60×36,
người 40×80); chuột phải = xóa khung dưới chuột; Enter/n = xong + khung sau; d/a = sau/trước; u = hoàn tác;
q = lưu và thoát. Chấm vàng = nhãn con trỏ chưa có khung — vẽ khung quái đè lên là nó được thay bằng tâm khung.
**Gán đủ cả 3 lớp trên mỗi khung**: thứ gì không có khung sẽ bị model học là "nền".
Khung lưu dạng `[x0, y0, x1, y1, lớp]` (lớp theo model: 0 quái, 1 người/NPC, 2 xác); khung cũ 4 số = quái.

## 3. Xuất dữ liệu

```bash
python tests/export_dataset.py datasets/lineage records_game/<A> records_game/<B> [--val-every 5]
```

Kết quả (chỉ lấy khung `todo: false`):

```
datasets/lineage/train2017/*.jpg   val2017/*.jpg                 ảnh đã che HUD giống bot (_blank_play_hud)
datasets/lineage/annotations/instances_{train,val}2017.json      COCO — định dạng gốc của YOLOX
datasets/lineage/labels/{train,val}2017/*.txt                    YOLO txt: "lớp cx cy w h" (0–1)
```

Lớp: `0 monster, 1 figure, 2 die` (COCO category_id = lớp + 1; YOLOX tự đổi về 0..2). Ảnh giữ kích
thước gốc (1187×890 từ máy game, 1280×960 từ docs/game_reference); YOLOX tự letterbox về 640.

## 4. Fine-tune YOLOX-tiny (bãi orc: xem mục 6)

### 4.1 Những điều model đang chạy yêu cầu (lineage_auto/vision/yolox_mobs.py)
- Đầu vào `images [1,3,640,640]`, float 0–255 **không chuẩn hóa**, letterbox giữ tỉ lệ, phần thừa
  ở phải/dưới tô 114 — giống `preproc` của YOLOX ≥ 0.2 (legacy=False).
- Đầu ra `output [1,8400,8]` = `cx, cy, w, h, obj, cls×3` **đã decode** → xuất ONNX với `--decode_in_inference`.
- 3 lớp theo thứ tự `monster, figure, die`.
- **Thứ tự kênh màu — lưu riêng cho từng model** (`HuntMap.channels` trong `lineage_auto/hunt_maps.py`):
  - 4 model đang có: `"rgb"` (giữ đúng cách bot vẫn đưa ảnh vào, không đổi kết quả nhận diện).
    Ghi nhận 23/11: fallen_spirit RGB 8/21 vs BGR 1/21; dragon_valley RGB 16/21 (fp 7) vs BGR 20/21 (fp 12).
  - **Mọi model train mới: `"bgr"` (chuẩn cố định, `hunt_maps.NEW_MODEL_CHANNELS`)** = đúng cách YOLOX chính
    thức đọc ảnh (cv2). Nhờ vậy train KHÔNG cần sửa dataset/preproc của YOLOX. Đừng đổi kênh khi train.
  - Thứ tự kênh của model đang dùng được ghi vào `meta.json` của mỗi bản ghi (`"channels"`).

### 4.2 Điểm bắt đầu: trọng số YOLOX chính thức
Không có `.pth` của các model đang dùng (ONNX không train tiếp được) → train từ `yolox_tiny.pth` chính thức
(COCO, tải ở trang Releases của YOLOX). Cần nhiều ảnh hơn so với tinh chỉnh từ model cũ: mục tiêu vài trăm
khung đã gán đủ 3 lớp mỗi bãi, có cả ngày và đêm. Nếu sau này có `.pth` cũ: dùng nó cho `-c` thay
`yolox_tiny.pth`, nhưng khi đó model đó dùng thứ tự kênh của nó (hỏi tác giả, thường là RGB) — ghi đúng vào
`channels` của HuntMap.

### 4.3 Các bước (máy có GPU NVIDIA)
```bash
git clone https://github.com/Megvii-BaseDetection/YOLOX && cd YOLOX && pip install -v -e .
```
`exps/lineage_tiny.py`:
```python
from yolox.exp import Exp as MyExp
class Exp(MyExp):
    def __init__(self):
        super().__init__()
        self.depth, self.width = 0.33, 0.375          # tiny
        self.num_classes = 3                           # monster, figure, die
        self.input_size = self.test_size = (640, 640)
        self.data_dir = "datasets/lineage"             # thư mục export_dataset.py
        self.train_ann, self.val_ann = "instances_train2017.json", "instances_val2017.json"
        self.max_epoch, self.no_aug_epochs = 80, 10
        self.flip_prob = 0.5                           # lật ngang được (góc nhìn đối xứng trái/phải)
        self.mosaic_scale = (0.8, 1.2)                 # quái luôn cùng cỡ trên màn hình: đừng co giãn mạnh
        self.exp_name = "lineage_tiny"
```
```bash
python tools/train.py -f exps/lineage_tiny.py -d 1 -b 16 --fp16 -c yolox_tiny.pth
python tools/export_onnx.py -f exps/lineage_tiny.py -c YOLOX_outputs/lineage_tiny/best_ckpt.pth \
       --output-name yolox_tiny_<bai>.onnx --decode_in_inference
```

### 4.4 Đưa vào bot và đo
1. Chép ONNX vào `model/`, thêm `HuntMap` trong `lineage_auto/hunt_maps.py` (key, tên ko/en, đường dẫn,
   **`channels=NEW_MODEL_CHANNELS`**).
2. `python tests/eval_detection.py --maps <key> --labels <bản ghi để riêng>/labels.json --images <…> [--conf X]`
   và chọn `conf` cho bãi (recall ≥ 90% mục tiêu PLAN 0.5; nhận nhầm được con trỏ lọc lại).
3. Smoke test, đóng gói, chạy chế độ 2 trên máy game và so sánh `hover_confirm_rate` / `wander`.

## 5. Hạn chế đã biết
- Nhãn tự động từ con trỏ (chế độ 1, quét lưới) chỉ là ĐIỂM quái, chưa có khung và chưa có xác/người →
  khung nào cũng phải xem lại bằng label_tool trước khi train.
- Nhãn quét lưới: quái di chuyển trong 2–4 giây quét → điểm có thể lệch so với ảnh chụp ngay trước khi quét.
- Bảng TeamViewer (góc phải dưới) che một phần ảnh; phần đó nằm trong vùng HUD bị che nên không ảnh hưởng train.

## 6. Bãi orc — quy trình đã chạy được trên máy dev (24/11, PLAN 0.20)

Máy dev: RTX 5060 Ti 16 GB, PyTorch 2.11 cu128 (Blackwell cần bản CUDA 12.8). Train trên GPU máy này được,
**không cần Colab**. Môi trường train tách riêng khỏi `.venv` đóng gói:

```powershell
python -m venv .venv_train
.venv_train\Scripts\python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
.venv_train\Scripts\python -m pip install numpy opencv-python loguru tqdm thop tabulate psutil tensorboard pycocotools onnx onnxruntime
git clone --depth 1 https://github.com/Megvii-BaseDetection/YOLOX train\YOLOX          # không pip install (khỏi cần MSVC)
curl -L -o train\yolox_tiny.pth https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_tiny.pth
```
Ba chỗ YOLOX không chạy thẳng với PyTorch mới / Windows (đã xử lý, không sửa mã YOLOX):
- bộ chấm COCO nhanh của YOLOX cần biên dịch C++ → `train/exps/orc_tiny.py` thay bằng pycocotools;
- `tools/export_onnx.py` gọi `torch.onnx._export` (đã bỏ) → dùng `train/export_onnx.py`;
- pycocotools đọc JSON bằng bảng mã Windows → `export_dataset.py` ghi COCO dạng ASCII.

### 6.1 Từ bản ghi tới ảnh để duyệt
```bash
python tests/analyze_records.py --config records_game/_upload/lineage_auto_config.json --reread-names <bản ghi>
python tests/prelabel.py --train records_game/20261124_111355_observe --test records_game/20261123_193903_observe
python tests/label_tool.py records_game/20261124_111355_observe --review      # rồi bản ghi test
```
- `analyze_records`: nhãn con trỏ + đọc lại tên quái (khung 1302 trước v9 đọc sai 궁수↔창병) + HP/MP/giết
  offline vào `frames_offline.jsonl` (không sửa `frames.jsonl`).
- `prelabel`: chọn ảnh (cách nhau ≥4 s, khác cảnh: camera dời hoặc quái đổi chỗ; ưu tiên điểm con trỏ chắc chắn,
  궁수/도끼병, quái con trỏ mà màu không bắt được = trong cỏ) + khung gợi ý: **glow** (quái orc phát sáng xanh vàng,
  đứng trên đất/cát), **cursor** (điểm con trỏ + loại đọc từ tên), **yolox** (model cũ ở ngưỡng thấp, chỉ giữ khung đủ
  xanh). Ghi `split` (train/test) + `suggest` vào labels.json. Test = bản ghi khác ngày + khác cỡ cửa sổ.
- `label_tool --review`: Tab chọn gợi ý, y nhận, x/chuột phải bỏ, t đổi loại, kéo đè = sửa khung, bấm trái =
  khung mặc định chỗ quái bị sót, **Enter = nhận hết + ảnh sau**. Thời gian từng ảnh lưu ở `review_sec`.

Kết quả chọn (24/11): train 110/600 ảnh (3,2 gợi ý/ảnh), test 50/307 ảnh (3,3/ảnh).
Nhìn 6 ảnh: quái trên đất trống gần như đều có khung; khoảng một nửa khung trong cỏ cao / trên người chơi là sai;
sót quái đứng chụm nhóm (1 khối màu rộng) và quái trong bụi tối. **Ước tính duyệt: 10–15 s/ảnh** (1–2 lần bỏ,
~1 lần vẽ lại, ~1 lần bấm thêm) → ~30–40 phút cho 160 ảnh. Số đo thật: label_tool in ra khi thoát.

### 6.1b Duyệt nhãn — LỆNH CHẠY (Windows, PowerShell, 24/11 v10)
Chọn lại 24/11 tối (PLAN 0.22): TRAIN 302 ảnh = 111355: 110 + 130457: 90 + 133425 (ĐÊM, đoạn đầu): 102;
TEST 90 ảnh = 193903: 50 (ngày, 1187) + 133425: 40 (ĐÊM, 30 % cuối, cách mọi ảnh train ≥30 s).
Python: `.venv` của repo (đã có opencv/onnxruntime). Mỗi lệnh mở một bản ghi; làm lần lượt, ảnh train trước:
```powershell
cd C:\Tool\lineage_auto_src
.venv\Scripts\python tests\label_tool.py records_game\20261124_111355_observe --review
.venv\Scripts\python tests\label_tool.py records_game\20261124_130457_observe --review
.venv\Scripts\python tests\label_tool.py records_game\20261124_133425_observe --review
.venv\Scripts\python tests\label_tool.py records_game\20261123_193903_observe --review
```
- Khi mở: in bảng phím + "x/y ảnh đã duyệt"; chỉ hiện ảnh CHƯA duyệt (thêm `--all` để xem lại cả ảnh xong).
- Đáy cửa sổ: thanh tiến độ "reviewed a/b (train c/d, test e/f)" của bản ghi đó.
- Lưu ngay sau MỖI thao tác (y/x/t/kéo/Enter). Thoát lúc nào cũng được (q, Esc hoặc nút X); chạy lại đúng lệnh đó
  là tiếp tục từ ảnh chưa duyệt đầu tiên. Ảnh chỉ tính "đã duyệt" khi bấm Enter/n.
- Ảnh đêm được làm sáng ×1,8 trên màn hình (file không đổi). Ban đêm khung "glow" (tím, "? glow") hay nằm trên
  cỏ/người chơi → x; khung "yolox" (từ model thử) thường đúng.
- Train được trên phần đã duyệt bất cứ lúc nào: export chỉ lấy ảnh `todo=false` (xem 6.2).

### 6.2 Train + xuất + đo (một lệnh)
```powershell
powershell -ExecutionPolicy Bypass -File train\train_orc.ps1 -Epochs 60 -Name orc_v1          # sau khi duyệt
powershell -ExecutionPolicy Bypass -File train\train_orc.ps1 -Epochs 40 -Name orc_trial -Trial # thử quy trình
```
Các bước: `export_dataset.py --classes single --split train` (1 lớp "orc"; xác/người/NPC bỏ = nền) → train
(`orc_tiny.py`: tiny, 640, kênh BGR đúng như YOLOX đọc ảnh = `channels="bgr"`, lật ngang, mosaic 0.8–1.2, không
mixup) → `train/export_onnx.py` → `model/yolox_tiny_blessed_orc.onnx` ([1,8400,6]) → `eval_detection --split test`.
Bot đọc đầu ra 6 cột được (chỉ lớp 0 = quái; figure/die = không có).

### 6.3 Kết quả TRAIN THỬ (24/11, chưa duyệt nhãn — chỉ để kiểm tra quy trình)
- Dữ liệu: 111355 (1302×976), 92 ảnh train / 18 val, 352 khung **gợi ý nhận mù** (`--use-suggestions`).
- 40 epoch, batch 8, fp16, GPU: **10,5 phút** (2 epoch đầu ~1,5 phút gồm khởi động). AP50 val 0,58 (so với chính
  khung gợi ý nên chỉ để tham khảo), AP50:95 0,38.
- Đo trên tập TEST (193903: 23/11, 1187×890, 50 ảnh, 43 quái đã được con trỏ xác nhận), mỗi model chạy riêng:

| model | conf | recall | thời gian/khung (CPU) |
|---|---|---|---|
| blessed_orc (thử) | 0.05 | 37/43 (86%) | 44 ms |
| blessed_orc (thử) | 0.15 | 35/43 (81%) | 44 ms |
| blessed_orc (thử) | 0.30 | 33/43 (77%) | 43 ms |
| dragon_valley | 0.02 (của nó) | 4/43 (9%) | 42 ms |

- Cột fp của eval_detection KHÔNG dùng được ở đây: ảnh test chưa duyệt, mỗi ảnh chỉ 1 con có nhãn (thường 3–5 con).
  Nhìn 6 ảnh test ở conf 0.3: ~15/19 khung đúng quái (~80%), sai = cỏ / người đứng sát quái; sót = nhóm chụm, bụi tối.
- Chạy nhiều model trong một lần `eval_detection` làm số ms sai (~500 ms do tranh luồng CPU) → đo từng model riêng.
- Model thử có `trial=True` trong `hunt_maps.py`: dùng được trên máy dev, **không đóng gói** (PyInstaller bỏ qua).
  Máy game không có file → khu orc vẫn ở chế độ thu dữ liệu (`has_model` kiểm cả file ONNX).

### 6.3b TRAIN THỬ 2 (24/11 tối, `-Trial -Name orc_trial2 -Epochs 40`, chưa duyệt nhãn)
302 ảnh train (102 đêm), 1348 khung gợi ý nhận mù, tăng cường màu mạnh (orc_tiny.py `strong_hsv`), 10,0 phút GPU.
Recall = quái được con trỏ xác nhận (ngày 45 điểm / 50 ảnh 193903, đêm 24 điểm / 40 ảnh cuối 133425):

| model | conf | recall NGÀY | recall ĐÊM | ms/khung CPU |
|---|---|---|---|---|
| thử 1 (24/11 trưa, 92 ảnh ngày) | 0.15 | 37/45 (82%) | 17/24 (71%) | 38 |
| thử 1 | 0.30 | 35/45 (78%) | 17/24 (71%) | 38 |
| **thử 2** | 0.10 | 41/45 (91%) | 22/24 (92%) | 40 |
| **thử 2** | 0.15 | 40/45 (89%) | 22/24 (92%) | 38 |
| **thử 2** | 0.20 | 40/45 (89%) | 21/24 (88%) | 38–42 |
| **thử 2** | 0.30 | 38/45 (84%) | 20/24 (83%) | 38–44 |

- Precision CHƯA đo được (cột fp so với 1 điểm/ảnh). Nhìn 6 ảnh test ở conf 0.3: khoảng 6–7/15 vòng đúng quái
  (~45 %); sai = chính người chơi / người chơi khác, bụi cỏ — đúng những khung "glow" sai đã được nhận mù khi train.
  → Model thử 2 KHÔNG đóng gói (vẫn `trial=True`), dù recall đã qua ngưỡng: số trên tập nhỏ, nhãn chưa duyệt.
- File `model/yolox_tiny_blessed_orc.onnx` giờ là thử 2 (thử 1 không giữ trong repo).

### 6.4 Việc tiếp
1. ~~Duyệt ảnh → train lại không `-Trial` → chọn `conf` → `trial=False` → đóng gói~~ XONG: orc_v1, mục 6.5.
2. ~~Thêm bản ghi BAN ĐÊM~~ XONG (133425 trong train + test).
3. Lặp: dùng model đã train làm nguồn gợi ý (`prelabel --map-model blessed_orc`) cho bản ghi mới — bắt được nhóm
   chụm và quái trong cỏ tốt hơn khối màu. Bản ghi "Ghi khi đang săn" với orc_v1 (v11) là nguồn tiếp theo.

### 6.5 orc_v1 — model ĐÓNG GÓI ĐẦU TIÊN (24/11, nhãn ĐÃ DUYỆT)
Lệnh: `train\train_orc.ps1 -Epochs 60 -Name orc_v1` (không `-Trial`), **10,8 phút** GPU, best AP val 26,68 (AP50:95).
`train_orc.ps1` dòng 26 và 53 gọi `.venv\Scripts\python.exe` (python hệ thống thiếu `mss`).
Đo trên tập TEST đã duyệt (recall / precision):

| conf | NGÀY 193903 (50 ảnh, 232 orc) | ĐÊM 133425 test (40 ảnh, 78 orc) |
|---|---|---|
| 0.1 | 84% / P82% | 77% / P81% |
| **0.2** | **83% / P84%** | **76% / P84%** |
| 0.3 | 82% / P86% | 73% / P84% |
| 0.4 | 81% / P92% | 71% / P83% |

38 ms/khung CPU. Ngưỡng đóng gói (≥85% ngày, ≥75% đêm): đêm đạt, ngày thiếu 1–2% → **người dùng chấp nhận** cho
thử săn thật vì bot còn xác nhận bằng con trỏ tấn công trước khi đánh (box sai = rê chuột thừa, không đánh nhầm).
Chọn **conf 0.2** (`HuntMap.conf`): giữ recall đêm ≥75%, precision 84%. `trial=False` → main.spec đóng gói model;
chọn khu `오염된 축복의 땅 - 오크의 땅` → bãi `blessed_orc`, bỏ tích "không dùng model".
Giả lập săn (`tests/test_hunt_replay.py`: `TargetingFeature.acquire` thật trên ảnh test, con trỏ = attack khi chuột
nằm trong box đã duyệt): có mục tiêu ở 48/50 ảnh ngày (96%) và 32/34 ảnh đêm có orc (94%); lần rê đầu trúng orc
45/48 và 27/32.

### 6.7 orc_v2 — thêm lớp "corpse" (PLAN 0.30 / 2, CHƯA TRAIN: chưa có nhãn xác)
Lần duyệt đầu đã XÓA các orc đang nằm → 4 bản ghi đã duyệt có 0 hộp corpse. Duyệt lại nhanh, chỉ thêm xác:

    .venv\Scripts\python.exe tests\label_tool.py records_game\20261124_133425_observe --corpse
    (lặp lại cho 111355, 130457, 193903; khung gần con trỏ thánh giá hiện trước; vẽ hộp quanh orc nằm/đang ngã,
     phím 8 = corpse, Enter = xong khung này cho lượt xác; khung đã duyệt lượt đầu vẫn giữ nhãn orc)

Train 2 lớp (orc = 0, corpse = 1; người chơi/NPC bỏ ra):

    powershell -ExecutionPolicy Bypass -File train\train_orc.ps1 -Name orc_v2 -Classes corpse -Out model\yolox_tiny_orc_v2.onnx

Bot không cần sửa mã: `vision/yolox_mobs.class_layout` đọc số lớp từ đầu ra ONNX (6 = 1 lớp, 7 = orc+corpse,
8+ = monster/figure/die). Hộp corpse → bỏ khỏi ứng viên (targeting, ≤20 px) + tín hiệu chết "die_box" (kill_fall)
+ vị trí cho nhặt đồ. Đo: eval_detection hiện chỉ chấm lớp orc; recall/precision lớp corpse cần thêm vào khi có nhãn.

### 6.8 orc_v2 (1 lớp, 25/11) — mặc định từ v18 (conf 0.3), orc_v1 chọn được ở Quét → Nâng cao → Model
Train: 111355 + 130457 + 133425 (train) + **092741** (132 ảnh đêm 1280×960, người chơi/cung thủ/slime/nhân vật = nền)
= 434 ảnh, 60 epoch, 17,3 phút GPU, best AP val 34,55. Test thêm: 30 ảnh đã duyệt cuối của 092741
(`split: "test"`, f_00682–f_00843; bản trước khi tách nằm trong git, commit 527d6e6).
File (v18–v19): orc_v2 = `model/yolox_tiny_blessed_orc{,_416,_320}.onnx`, orc_v1 = `..._v1.onnx`. Từ v20 đổi lại, xem 6.10.
Recall / precision ở conf 0.2 (v2 ở 0.3 trong ngoặc), "char" = box trên chính nhân vật (≤45 px quanh char_anchor):

| tập | orc_v1 | orc_v2 |
|---|---|---|
| ngày 193903 1187×890 (50 ảnh duyệt) | 83% / P84%, char 2 | 83% / P86% (83% / P89%), char 1 |
| đêm 133425 1302×976 (40 ảnh duyệt) | 76% / P84% | 77% / P81% (76% / P84%) |
| đêm 092741 1280×960 (30 ảnh duyệt) | 95% / P90% | 96% / P95% (96% / P96%) |
| đêm 183803 1280×960 (58 điểm con trỏ) | 58/58 | 54/58 (54/58) |
| 223510 1334×1008 (58 điểm con trỏ) | 58/58, char 17 | 56/58, char 20 |

ms/khung bằng nhau (cùng kiến trúc). Hai tập con trỏ nghiêng về v1 (bot rê chuột theo box của v1 lúc ghi), nhưng
1 ca sót của v2 là thật (183803 f_00024: 오크 전사 trong cỏ cao). Chưa có ảnh 1334×1008 nào được duyệt.

### 6.9 타락한 축복의 땅 (4 mùa, orc tím) → orc_v3 (PLAN 0.37, 25/11) — bãi `fallen_blessed` từ v19
8 bản quan sát 1334×1008 nhập từ `records_game/spring_summer_autumn/*.zip` thành
`records_game/<started>_observe_<spring|summer|autumn|winter>_<day|night>` (meta + frames.jsonl: `real_map` sửa
thành "타락한 축복의 땅의 봄/여름/가을/겨울"; bản ghi gốc ghi nhầm "오크의 땅"). Khu yêu tinh:
`20261124_230953_observe_spring_day_elf` (cùng bản đồ "타락한 축복의 땅의 봄", khu khác; meta `"zone": "fallen_blessed_elf"`, để sau). Ô chọn khu chọn theo LOẠI QUÁI (`zone_name`): "타락한 축복의 땅 (봄/여름/가을/겨울) - 오크" / "타락한 축복의 땅의 봄 - 요정"; bản ghi mới ghi thêm `"zone"` = khoá catalog, analyze_records ưu tiên nó hơn tên bản đồ.
Catalog `fallen_blessed.json`: một file cho 4 mùa (`real_maps`), 5 loại orc, `hunt_map: null` (chưa có model).

**Zero-shot orc_v2** (điểm con trỏ attack = nhãn yếu, khớp ≤ 60 px):

| bản ghi | điểm | conf 0.1 | conf 0.3 |
|---|---|---|---|
| xuân ngày | 498 | 3% | 1% |
| hạ ngày | 279 | 3% | 1% |
| thu ngày | 419 | 1% | 0% |
| đông ngày | 494 | 6% | 6% |
| hạ đêm | 523 | 2% | 1% |
| thu đêm | 441 | 2% | 1% |
| đông đêm | 403 | 1% | 1% |

→ Giả thuyết PLAN 0.20 "cùng chủng loại khác màu, model học hình dáng" **SAI** với orc_v2 (dù đã train với
`strong_hsv` hue ±0,15): orc tím gần như vô hình với nó (~0,1 box/khung). Đã xem ảnh: nhãn con trỏ đúng.

**prelabel** (`--glow purple`: khối tím đóng kín, chỉ lọc kích thước — các bộ lọc của glow xanh bỏ mất 70–90 % orc tím;
49–81 % điểm con trỏ nằm trong một box tím, 2–5 box/khung): mỗi bản 32 train + 8 test (test = 30 % cuối bản ghi, cách
ảnh train ≥ 30 s → test riêng từng mùa/ngày-đêm), cách nhau ≥ 12 s. Kết quả: 217 train + 56 test = 273 ảnh
(hạ ngày chỉ 25+8: bản ghi 10 phút), 5,1 gợi ý/ảnh (glow 1111, cursor 176, cursor+glow 90, yolox 3).
Box tím sai hay gặp: người chơi có hiệu ứng tím, bóng cây tối; quái đứng sát nhau = 1 box → bấm thêm.

    python tests/prelabel.py --train <rec>:32 --test <rec>:8 [... 7 bản] --gap 12 --glow purple --map-model blessed_orc

Duyệt (mỗi lệnh một bản, như 6.1b):

    .venv\Scripts\python tests\label_tool.py records_game\20261124_235143_observe_spring_day --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_001022_observe_summer_day --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_003058_observe_autumn_day --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_005357_observe_winter_day --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_012808_observe_summer_night --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_015330_observe_autumn_night --review
    .venv\Scripts\python tests\label_tool.py records_game\20261125_021734_observe_winter_night --review

Loại quái hiện ở gợi ý (궁수/전사/"orc") đọc bằng ảnh tên của 오크의 땅 nên không tin được; train 1 lớp "orc" nên
không ảnh hưởng. Chưa có xuân ĐÊM.
Train orc_v3 sau khi duyệt (một model orc chung: 오크의 땅 + 4 mùa; mọi catalog có `group: "orc"` → 1 lớp):

    powershell -ExecutionPolicy Bypass -Command "& .\train\train_orc.ps1 -Epochs 60 -Name orc_v3 -Out model\yolox_tiny_blessed_orc_v3.onnx -Train @('records_game\20261124_111355_observe','records_game\20261124_130457_observe','records_game\20261124_133425_observe','records_game\20261125_092741_hunt','records_game\20261124_235143_observe_spring_day','records_game\20261125_001022_observe_summer_day','records_game\20261125_003058_observe_autumn_day','records_game\20261125_005357_observe_winter_day','records_game\20261125_012808_observe_summer_night','records_game\20261125_015330_observe_autumn_night','records_game\20261125_021734_observe_winter_night') -Test @()"

**orc_v3** (25/11 tối): 273 ảnh đã duyệt (1355 box), train = 4 bản 오크의 땅 + 7 bản orc tím (651 ảnh), 60 epoch,
17,9 phút GPU, best AP val 36,05. Chấm theo TÂM BOX ĐÃ DUYỆT (điểm con trỏ không ai vẽ box = không phải orc), nên số
của 오크의 땅 hơi khác bảng 6.8. Recall / precision:

| tập (ảnh test) | orc_v2 @0.3 | orc_v3 @0.2 | orc_v3 @0.3 | orc_v3 @0.4 |
|---|---|---|---|---|
| 오크의 땅 ngày 193903 (50) | 87% / P88% | 90% / P83% | 88% / P86% | 87% / P89% |
| 오크의 땅 đêm 133425 (40) | 81% / P80% | 83% / P80% | 80% / P83% | 80% / P85% |
| 오크의 땅 đêm 092741 (30) | 96% / P96% | 96% / P92% | 93% / P95% | 93% / P95% |
| xuân ngày (8) | 0% | 91% / P94% | 91% / P94% | 88% / P97% |
| hạ ngày (8) | 0% | 90% / P97% | 90% / P99% | 90% / P100% |
| hạ đêm (8) | 0% | 94% / P97% | 91% / P100% | 91% / P100% |
| thu ngày (8) | 0% | 78% / P100% | 78% / P100% | 78% / P100% |
| thu đêm (8) | 0% | 89% / P91% | 87% / P91% | 87% / P91% |
| đông ngày (8) | 0% | 79% / P87% | 79% / P94% | 78% / P96% |
| đông đêm (8) | 0% | 91% / P100% | 88% / P100% | 84% / P100% |

ms/khung (1 luồng, 30 ảnh 1334×1008): v2 ≈ v3 ≈ 50 ms ở 640, 24 ms ở 416, 16 ms ở 320.
Ở 오크의 땅 không ngưỡng nào của v3 bằng hoặc hơn v2 ở MỌI chỉ số (0.2: recall hơn, precision kém; 0.3/0.4: precision
hơn, hụt 1–2 orc đêm) → theo quy tắc, giữ 2 model: `blessed_orc` = orc_v2, bãi mới `fallen_blessed` = orc_v3
(`model/yolox_tiny_fallen_blessed{,_416,_320}.onnx`, conf 0.3); catalog `fallen_blessed` trỏ tới nó.
Ảnh tên dòng chat 5 orc tím: `names/fallen_blessed/<class>_chat.png` (thu ngày f_00036/306/331, xuân ngày
f_00306/681); `--check`: thu ngày 16 lượt giết đọc được, hạ đêm 9.

### 6.10 Chấm ở cỡ đầu vào của máy game → 오크의 땅 quay về orc_v1 (PLAN 0.39, 25/11) — mặc định từ v20
Bảng 6.8 chỉ chấm ở 640; máy game chạy 416 (scan.input_size). Recall (split test, P trong ngoặc):

| tập | v1@0.2 640 | v1@0.2 416 | v1@0.2 320 | v2@0.3 640 | v2@0.3 416 | v2@0.3 320 |
|---|---|---|---|---|---|---|
| ngày 193903 | 83% (84) | 72% (94) | 50% (92) | 83% (89) | 68% (95) | 36% (94) |
| đêm 133425 | 76% (84) | 67% (87) | 37% (83) | 76% (84) | 58% (88) | 42% (97) |
| đêm 092741 | 95% (90) | 88% (96) | 61% (94) | 96% (96) | 85% (96) | 64% (98) |

`blessed_orc` = orc_v1 (`yolox_tiny_blessed_orc{,_416,_320}.onnx`), `blessed_orc_v2` = orc_v2 (đóng gói 640).
Lệnh (quy tắc mới, cỡ lấy từ config máy game):
`python tests/eval_detection.py --maps blessed_orc,blessed_orc_v2 --split test --labels records_game/<rec>/labels.json
--images records_game/<rec> --config records_game/<hunt mới nhất>/lineage_auto_config.json`.

### 6.11 Orc cung thủ 타락한 축복의 땅 — dữ liệu từ video khách (rc13.3, 01/12) — CHƯA TRAIN

Nguồn: `records_game/LC_2026_12_01_214230_Screen.mp4` (Elf, mùa xuân, ban ngày), 743 ảnh 1 fps đã cắt ở
`records_game/hard_cases/work/video_20261201_214230/`. Đã chạy (không cần chạy lại):

    python train/video_batches.py records_game/hard_cases/work/video_20261201_214230 --map "타락한 축복의 땅의 봄"
    python tests/prelabel.py --train records_game/hard_cases/work/video_20261201_214230_b1:999 ... _b6:999 --n-test 0 --gap 0 --map-model fallen_blessed --yolox-conf 0.3 --glow none

→ 6 đợt `_b1` .. `_b6` (123-124 ảnh, prelabel chọn 630/743 ảnh — bỏ ảnh gần trùng), 3169 khung gợi ý của orc_v3
(5,0/ảnh). `--glow purple` KHÔNG dùng: hoa anh đào tím ra 3650 khung rác. Prelabel chạy khi vùng che còn rộng (x < 215, y 120-500): hàng tên Party không có khung gợi ý (đúng: không phải quái).

Duyệt (mỗi đợt ~15-20 phút, phím như 7.1; nhớ gán lớp 4 = orc_archer cho orc cầm cung):

    python tests/label_tool.py records_game/hard_cases/work/video_20261201_214230_b1 --review
    ... _b2 .. _b6

Train orc_v5 (sau khi duyệt xong; từ orc_v3, + 6 đợt video + hard case cũ):

    .venv_train\Scripts\python.exe -c "import torch; c=torch.load('train/YOLOX_outputs/orc_v3/best_ckpt.pth', weights_only=False); torch.save({'model': c['model']}, 'train/orc_v3_init.pth')"
    powershell -ExecutionPolicy Bypass -Command "& .\train\train_orc.ps1 -Epochs 40 -Name orc_v5 -Out model\yolox_tiny_fallen_blessed_v5.onnx -Init '..\orc_v3_init.pth' -Train @(<11 bản ghi của orc_v3 ở 6.9>,'records_game\hard_cases\work\all\DESKTOP-6TSP63T','records_game\hard_cases\work\all\DESKTOP-G1RN30H','records_game\hard_cases\work\video_20261201_214230_b1','records_game\hard_cases\work\video_20261201_214230_b2','records_game\hard_cases\work\video_20261201_214230_b3','records_game\hard_cases\work\video_20261201_214230_b4','records_game\hard_cases\work\video_20261201_214230_b5') -Test @()" > train\train_orc_v5.log 2>&1
    (train\YOLOX) python ..\export_onnx.py -f ..\exps\orc_tiny.py -c ..\YOLOX_outputs\orc_v5\best_ckpt.pth -o ..\..\model\yolox_tiny_fallen_blessed_v5_416.onnx --size 416   (và 320)

Đợt `_b6` (cuối video) để làm bộ so sánh, không train. So sánh (cùng quy tắc 7.2: recall gần tăng, box sai không
tăng, ms <= 1,2 lần):

    python train/compare_models.py model/yolox_tiny_fallen_blessed.onnx model/yolox_tiny_fallen_blessed_v5.onnx --map fallen_blessed --size 416 --hard records_game/hard_cases/work/video_20261201_214230_b6 records_game/hard_cases/work/all/DESKTOP-6TSP63T records_game/hard_cases/work/all/DESKTOP-G1RN30H --zone 타락한

Số liệu khởi điểm (371 khung 0,5 fps, conf 0,3): orc_v3_416 4,33 box/khung (13 khung 0 box), orc_v4_416 4,59 (11),
orc_v3_640 4,62 (10), orc_v1_416 0,87 (161).

### 6.12 Bộ ĐÊM cho orc_v5 — mG1RN30H/20261202_005134 (rc13.5, 02/12) — ĐÃ CHIA ĐỢT + GỢI Ý (04/12), CHỜ DUYỆT

04/12: 2 lệnh dưới đã chạy: b1-b4 = 114/114/114/115 ảnh, prelabel chọn 344 (97/83/77/87, 3,9 gợi ý yolox / ảnh).

Ban đêm model 320 mất ~25 % box (005134: 2,59 so với 3,45 box/khung; 25/457 khung 0 box) → rc13.5 cho Elf đánh ở
416 (`detector.ELF_FIGHT_SIZE`) và cảnh báo vàng khi `scan.input_size` < 416 trên bãi orc. 461 ảnh đêm đã chép ở
`records_game/hard_cases/work/night_20261202_005134/` (kèm events / frames / meta của bản ghi). Chia đợt và gợi ý
khung giống bộ ngày (6.11):

    python train/video_batches.py records_game/hard_cases/work/night_20261202_005134 --map "타락한 축복의 땅 (봄/여름/가을/겨울) - 오크" --per 115
    python tests/prelabel.py --train records_game/hard_cases/work/night_20261202_005134_b1:999 --train records_game/hard_cases/work/night_20261202_005134_b2:999 --train records_game/hard_cases/work/night_20261202_005134_b3:999 --train records_game/hard_cases/work/night_20261202_005134_b4:999 --n-test 0 --gap 0 --map-model fallen_blessed --yolox-conf 0.25 --glow none

(conf 0,25 thay vì 0,3: ảnh tối, model hiện tại cho điểm thấp hơn; khung thừa sẽ bị xoá khi duyệt.) Duyệt:

    python tests/label_tool.py records_game/hard_cases/work/night_20261202_005134_b1 --review
    ... _b2 .. _b4

Khi train orc_v5 (6.11) thêm `'records_game\hard_cases\work
ight_20261202_005134_b1'` .. `_b3` vào -Train; giữ `_b4`
làm bộ so sánh ĐÊM cho compare_models (cùng lệnh 6.11, thêm `records_game/hard_cases/work/night_20261202_005134_b4`
vào --hard). Điều kiện nhận model: box/khung ban đêm ở 416 >= 3,4 (mức 640 hiện tại), không thêm box sai.

### 6.13 해적섬 (Pirate Island) → pirate_v1 (04/12) — NHÃN CHỜ DUYỆT, CHƯA TRAIN

Bản ghi: `records_game/20261202_002114_observe` (đêm, 784 khung, thiếu 22 ảnh cuối) + `20261202_012315_observe`
(ngày, giải nén từ zip). meta ghi nhầm "타락한 축복의 땅" → luôn `--set-map pirate_island`. Quái không phải orc: không
gợi ý glow, không model orc; gợi ý = điểm con trỏ + khung từ chuyển động giữa 2 khung liền nhau (`--motion`, bỏ cặp
khung có > 5 vùng động = camera đi), `--fill` lấp chỉ tiêu bằng khung không có gợi ý (người duyệt tự vẽ).

    python tests/analyze_records.py --set-map pirate_island records_game/20261202_002114_observe records_game/20261202_012315_observe
    python tests/prelabel.py --train records_game/20261202_002114_observe:125 --test records_game/20261202_002114_observe:30 --train records_game/20261202_012315_observe:125 --test records_game/20261202_012315_observe:30 --n-train 250 --n-test 60 --glow none --no-yolox --motion --fill --test-tail 0.25
    python tests/label_tool.py records_game/20261202_002114_observe --review
    python tests/label_tool.py records_game/20261202_012315_observe --review

Kết quả chọn: train 136 (đêm 59 / ngày 77), test 36 (đêm 17 / ngày 19; 25 % cuối mỗi bản ghi, cách train >= 30 s);
chưa đủ 250 / 60 vì người chơi đứng săn một chỗ: luật "khác cảnh" chỉ còn chừng đó cảnh. Cần 1-2 bản ghi nữa (đi
nhiều chỗ) để đủ. Lớp nhãn: `pirate_mob` (catalog `data/monsters/pirate_island.json`) + corpse nếu >= 50 box.
Sau duyệt: train theo 6.2 `-Name pirate_v1` → `model/yolox_tiny_pirate_island.onnx` (HuntMap `pirate_island`,
conf 0,3 tạm), đo `eval_detection.py --labels <bản ghi>/labels.json --images <bản ghi>` ngày / đêm.
Tên bãi trên HUD: `data/map_names/pirate_island.png` (đêm, chữ hồng) + `pirate_island_day.png` (ngày, chữ trắng trên
cỏ); đọc mỗi `session.MAP_HUD_SEC` 10 s khi săn / quan sát → frames.jsonl `real_map_hud`, khác bãi đã chọn 2 lần
liền → dòng cam `warn_map_hud` + event `map_hud`.

**pirate_v0 (rc13.10.1, 04/12):** train 6.2 trên 136 ảnh đã duyệt (114 train / 22 val), 80 epoch →
`model/yolox_tiny_pirate_v0.onnx` (bản chép tạm ở `model/yolox_tiny_pirate_island.onnx` để `--map-model pirate_island` /
`eval_detection --maps pirate_island` dùng được; HuntMap vẫn `trial=True`, không đóng gói). Test 36 ảnh, 640, conf 0,3:
ngày 56/71 (79 %), đêm 74/84 (88 %), 2 fp (precision 97–100 %).
Bản ghi `20261204_061327_observe` (ngày, Quân Chủ đi nhiều khu, đủ 7 loài): tên 7 loài cắt từ khung này
(`names/pirate_island/`), `monster_names` của 36 khung attack điền bằng mắt (f_00141 lúc ghi đọc nhầm 슬라임).

    python tests/analyze_records.py --set-map pirate_island records_game/20261204_061327_observe
    python tests/prelabel.py --train records_game/20261204_061327_observe:100 --test records_game/20261204_061327_observe:25 --n-train 100 --n-test 25 --glow none --map-model pirate_island --yolox-conf 0.2 --test-tail 0.25 --fill
    python tests/label_tool.py records_game/20261204_061327_observe --review

Chọn được train 45 / test 14 (374 s, cách >= 4 s, luật khác cảnh; 25 % cuối có 32 s đứng yên). Gợi ý: khung pirate_v0
dưới con trỏ (`cursor+yolox`, đúng cỡ heo / gấu / vẹt) + khung pirate_v0 conf >= 0,2. Sau duyệt: pirate_v1 trên cả 3 bản
ghi → `model/yolox_tiny_pirate_island.onnx`, nhận khi ngày >= 90 %, đêm >= 85 %, không box trên người / pet / hòm.

**pirate_v1 (05/12): CHƯA NHẬN.** 181 ảnh train (151 / val 30, 1625 box) 100 epoch → `model/yolox_tiny_pirate_v1.onnx`
(chép ở `model/yolox_tiny_pirate_island.onnx`, HuntMap vẫn `trial=True`). Test 50 ảnh, 640, chỉ đếm box trong vùng bot
nhìn (`yolox_mobs._blank_play_hud`: x > 0,86·rộng = minimap / cột buff bị tô đen trước YOLOX; 68 / 349 box test nằm
đó, `eval_detection.py` vẫn đếm chúng là trượt → 79–90 %):

| conf | model | ngày | đêm | fp | ghi chú |
|---|---|---|---|---|---|
| 0,3 | v0 | 206/210 (98 %) | 70/71 (99 %) | 9 | 2 trên người chơi (061327 f_00290 / 00320) |
| 0,3 | v1 | 205/210 (98 %) | 70/71 (99 %) | 28 | ~13 trên chó cưng (chuồng 펫 관리인 한스, f_00285-320), 5 người chơi, hàng rào gỗ |
| 0,6 | v1 | 190/210 (90 %) | 68/71 (96 %) | 13 | vẫn 8 ở khu làng |

Loài: nhãn test chỉ có `wild_venom` (42 box, 39 ở cột buff, người duyệt gán 1 phím cho mọi con heo) → không đo được
theo loài. Nhãn train 061327 có ~15 box trên icon HUD / minimap (gợi ý v0 nhận nhầm), vô hại khi săn (vùng bị tô đen).
Cần: khung âm (không box) ở làng / cạnh người chơi / pet / 작은 상자 → pirate_v2.

**rc13.10.2 (05/12): pirate_v0 là model tạm của 해적섬** (HuntMap bỏ trial, conf 0,3, có bản 416 / 320 — ở 416
recall ngày còn 83 %, máy game Quân Chủ chạy 640). Lớp an toàn theo tên: catalog `strict_names` (CLAUDE.md rc13.10.2).
Sửa nhãn 061327: 149 box `wild_venom` không chứa điểm con trỏ đọc tên 베놈 → `pirate_mob` (label_tool cũ mặc định lớp
đầu tiên = wild_venom; nay mặc định lớp group, phím 1 베놈 nâu / 2 팡 đỏ / 3 매직 đen gai / 4 블루 테일 / 5 리자드맨 /
6 곰 / 7 패롯); xoá 17 box train chỉ có icon HUD / minimap → danh sách `records_game/20261204_061327_observe/
removed_hud_boxes.json` (bản cũ ở scratchpad của phiên). Đo mới: `eval_detection.py ... --mask-hud`.
**pirate_v2 (chờ dữ liệu):** bản ghi làng 2-3 phút (cạnh 펫 관리인, chó cưng, người chơi, 작은 상자) → ~30 khung âm
(duyệt không vẽ box) → train v2, so v0 / v1 / v2: recall ngày / đêm (--mask-hud), FP trên người / pet / hòm. Nhận khi
recall >= 95 % và FP người / pet / hòm = 0.

**rc13.10.3 (04/12):** bãi 해적섬 chỉ có quái (+ người chơi khác); NPC / chó / pet chỉ ở làng (Safety zone, bot đã
không đánh) → chọn model theo recall vùng nhìn và FP NGOÀI làng (khung có nhãn "Safety zone" bỏ khỏi phép đếm FP):

| conf | model | recall ngày | recall đêm | FP ngoài làng | FP trong làng |
|---|---|---|---|---|---|
| 0,3 | v0 | 206/210 (98 %) | 70/71 (99 %) | 7 | 2 |
| 0,3 | v1 | 205/210 (98 %) | 70/71 (99 %) | 8 | 20 |
| 0,5 | v0 | 94 % | 97 % | 4 | 1 |
| 0,5 | v1 | 94 % | 99 % | 6 | 12 |

7 FP ngoài làng của v0: 5 heo thật trong đám đông (nhãn thiếu), 1 vật nhỏ trên đất, 1 cái máng - 0 trên người chơi.
→ v0 giữ làm model chính. Bản ghi làng `20261204_224029_observe` (ngày, Safety zone, 104 khung): `analyze_records
--set-map pirate_island`, 30 khung âm (train 22 / test 8 = 25 % cuối, cách nhau >= 3 s, ưu tiên khung v0 nhận nhầm,
con trỏ npc / attack, chuồng sói f_00068-75) → `label_tool records_game/20261204_224029_observe --review` (Enter, không
vẽ). Tên cắt từ bản ghi này: 늑대 (sói chuồng làng - con trỏ ATTACK, f_00070), 돼지 (f_00029), 도일의 개 (f_00008) =
`no_attack`. Không thấy 펫 관리인 한스 (NPC thấy: 도일, 카루, 마르셀, 루케인, 쿠드 [창고지기], 바란 [장비 세공사]).

**pirate_v2 (04/12): CHƯA NHẬN, v0 giữ.** 3 bản ghi + 30 khung âm làng đã duyệt (0 box): 170 train / 33 val, 1608 box,
100 epoch, 20,6 phút → `model/yolox_tiny_pirate_v2.onnx` (không commit). Test 50 ảnh + 8 khung âm làng, 640,
vùng nhìn; FP ngoài làng = khung không đọc ra "Safety zone":

| conf | model | ngày | đêm | FP ngoài làng | FP trong làng | FP trên 8 khung âm làng |
|---|---|---|---|---|---|---|
| 0,3 | v0 | 206/210 (98 %) | 70/71 (99 %) | 7 | 4 | 2 |
| 0,3 | v1 | 205/210 (98 %) | 70/71 (99 %) | 10 | 30 | 12 |
| 0,3 | v2 | 201/210 (96 %) | 69/71 (97 %) | 8 | 5 | 0 |
| 0,4 | v0 | 204/210 (97 %) | 69/71 (97 %) | 6 | 2 | 1 |
| 0,4 | v2 | 199/210 (95 %) | 69/71 (97 %) | 7 | 1 | 0 |

Tiêu chí (recall >= 95 %, FP ngoài làng <= 7 của v0): ở conf 0,3 (conf của HuntMap) v2 trượt (8 FP); ở 0,4 v2 vừa
đạt (95 %, 7) nhưng v0 cùng 0,4 tốt hơn ở cả hai (97 %, 6). v2 chỉ hơn ở khung âm làng (0 so với 2), nơi luật
Safety zone + tên 늑대 / 돼지 / 도일의 개 đã chặn. FP ngoài làng của cả hai: heo thật trong đám đông (thiếu nhãn) +
1 cái máng, 0 trên người chơi. v1 (conf 0,3): 10 FP ngoài làng - 2 khung làng không đọc ra Safety zone.

**pirate_v3 (07/12), dữ liệu (đã duyệt xong, kết quả ở dưới):** 2 video 06/12 (`LC_2026_12_06_200352` / `212040`) cắt 2 fps, giữ 1 ảnh / 4 s
→ 4 đợt ở `records_game/pirate_v3_work/` : `pick_v200352_b1` (71), `_b2` (72), `pick_v212040_b1` (94), `_b2` (94) = 331
ảnh, 1786 khung gợi ý của pirate_v2 conf 0,2 (`pirate_v3_work/prelabel_v2.py`; v0 bỏ sót nhiều hơn), 13 ảnh đêm.
Cuối video 2 là làng (người chơi, NPC): xoá hết khung ở đó. Duyệt (~1-1,25 giờ):

    python tests/label_tool.py records_game/pirate_v3_work/pick_v200352_b1 --review     (rồi _b2, pick_v212040_b1, _b2)

Train từ pirate_v2 (new_1_ks / new_6_ct là holdout, không đưa vào):

    .venv_train\Scripts\python.exe -c "import torch; c=torch.load('train/YOLOX_outputs/pirate_v2/best_ckpt.pth', weights_only=False); torch.save({'model': c['model']}, 'train/pirate_v2_init.pth')"
    powershell -ExecutionPolicy Bypass -Command "& .\train\train_orc.ps1 -Epochs 60 -Name pirate_v3 -Out model\yolox_tiny_pirate_v3.onnx -Init '..\pirate_v2_init.pth' -Train @('records_game\20261202_002114_observe','records_game\20261202_012315_observe','records_game\20261204_061327_observe','records_game\20261204_224029_observe','records_game\pirate_v3_work\pick_v200352_b1','records_game\pirate_v3_work\pick_v200352_b2','records_game\pirate_v3_work\pick_v212040_b1','records_game\pirate_v3_work\pick_v212040_b2') -Test @()"

Holdout (64 khung đêm của new_1_ks + new_6_ct, 640, conf 0,3, ĐẾM BẰNG MẮT trên ảnh đã vẽ khung - ước lượng, không có
nhãn): v0 ~38/64 quái, ~3 khung sai; v2 ~47/64, ~3 khung sai. Phần hơn gần như toàn 블루 테일. Cả hai đều trượt 블루 테일
đứng giữa đồng đội: cần nhãn cho cảnh đó. hover_confirm_rate 0,027 / 0,085 của 2 bản này là lỗi đếm (tính cả
hover_probe giữa trận), số thật 82 % (elf) - sửa ở rc13.11.13.

**pirate_v3 đã train (07/12, rc13.11.14) - CHỌN ĐƯỢC, v0 vẫn mặc định.** 4 đợt đã duyệt: 445 train / 89 val, 3152 box (763 box nằm
dưới HUD bị che đã bỏ: `export_dataset`), 100 epoch từ pirate_v2. Holdout = 64 khung đêm new_1_ks + new_6_ct
(`pirate_v3_work/make_holdout.py`, nhãn mắt; chấm: `pirate_v3_work/score.py`), conf 0,3, bỏ nhãn dưới HUD:

| 640 | đêm holdout | box sai | 블루 테일 | đêm 002114 | ngày (3 bản) | box sai còn lại |
|---|---|---|---|---|---|---|
| v0 | 40/64 (62 %) | 2 | 2/23 | 71/72 | 206/210 (98 %) | 11 |
| v2 | 48/64 (75 %) | 3 | 10/23 | 70/72 | 201/210 (96 %) | 13 |
| v3 | 61/64 (95 %) | 6 | 21/23 | 71/72 | 193/210 (92 %) | 9 |

416, đêm holdout: v0 23/64 (4 sai), v2 35 (0), v3 45 (2). Luật "box sai không tăng" không đạt ở 640 (2 → 6: 3 xác 블루 테일,
3 chỗ người chơi / bụi cây) nên v0 giữ mặc định. `compare_models` trên 3 bản observe không dùng được (meta của chúng
ghi fallen_blessed nên nó chấm model orc).

**pirate_v4 đã train (08/12, rc13.11.16) - MẶC ĐỊNH.** 709 train / 141 val (4 bản ghi + 4 đợt v3 + 316 khung v4, gồm 63 khung
không có gợi ý), 100 epoch từ pirate_v3 (`train/pirate_v3_init.pth`), 35 phút, AP val 56,5. `pirate_v3_work/score.py`, conf 0,3 (đúng /
box sai; "63 khung" đã được train, chỉ tham khảo):

| cỡ | model | đêm cũ 64 khung | đêm mới 45 khung | đêm 002114 | ngày 210 | 63 khung bị sót |
|---|---|---|---|---|---|---|
| 640 | v0 | 40/64, 2 | 114/182, 7 | 71/72, 2 | 206, 7 (+2 làng) | 33/88 |
| 640 | v3 | 61/64, 6 | 167/182, 8 | 71/72, 4 | 193, 5 | 59/88 |
| 640 | v4 | 61/64, 2 | 177/182, 14 | 71/72, 3 | 201, 5 | 88/88 |
| 416 | v0 | 23/64, 4 | 92/182, 4 | 67/72, 2 | 175, 3 | 18/88 |
| 416 | v3 | 45/64, 2 | 142/182, 1 | 69/72, 3 | 181, 0 | 35/88 |
| 416 | v4 | 55/64, 9 | 163/182, 6 | 68/72, 4 | 185, 2 | 77/88 |

Chọn v4: ở 640 (máy game, GPU) đêm 228 -> 238/246, box sai 14 -> 16. Ở 416 box sai tăng 3 -> 15 (xem bằng mắt: 4 là một bụi cây
lặp lại, 4 là một chỗ người chơi bị độc lặp lại) - máy chạy 416 thấy đánh hụt thì chọn lại pirate_v3.

**pirate_v4 (08/12), dữ liệu (đã duyệt):** `records_game/pirate_v4_work/` (`cut.py`, `pick.py`, `prelabel_v3.py`), gợi ý = v3 conf 0,2. Video
130838 không dùng: là 말하는 섬 / 기란 / 다엔, không phải 해적섬. Train 253 khung (244 đêm): `pick_v152238_b1` 147, `pick_v190911_b1` 58,
`pick_v081400_b1` 48. Holdout đêm mới 45 khung (không train): `hold_v152238_b1` 28 (285-345 s, 560-600 s), `hold_v190911_b1` 17 (300-380 s).

    python tests/label_tool.py records_game/pirate_v4_work/hold_v152238_b1 --review     (rồi hold_v190911_b1, pick_v152238_b1, pick_v190911_b1, pick_v081400_b1)

v0 / v3 hiện tại (conf 0,3; 64 khung đêm cũ / 3 bản ngày): 640: v0 40/64 đêm, 206/210 ngày; v3 61/64, 193/210. 416: v0 23/64, 175/210;
v3 45/64, 181/210. 640 trên GPU máy dev 3,6 ms.

## 7. Vòng tự học từ hard case (PLAN 3.1)

    python train/hard_cases_prep.py          # zip của các máy ở records_game/hard_cases/<máy>_<ngày>.zip

Ra `records_game/hard_cases/work/all/<máy>/` (ảnh + labels.json), `work/all/normal/` (khung đã duyệt, không cần
làm gì), `work/all/manifest.json` (số liệu). Mọi ảnh hard case là "todo" cho tới khi bạn bấm Enter trên nó.

### 7.1 Duyệt (bước 3) — mỗi đợt ~15 phút, bấm `q` để lưu và nghỉ, mở lại sẽ tiếp từ ảnh chưa xong

    python tests/label_tool.py records_game/hard_cases/work/all/DESKTOP-6TSP63T --review   # đợt 1, 2, 3 (~115 ảnh/đợt)
    python tests/label_tool.py records_game/hard_cases/work/all/DESKTOP-G1RN30H --review   # đợt 4, 5 (~110 ảnh/đợt)

Trên ảnh: chấm vàng = chỗ con trỏ hiện kiếm (chắc chắn có quái ở gần), khung tím = đề xuất (chưa phải nhãn).
Khung tím đầu tiên là con quái của ca này: box của model (ca "auto") hoặc box ước lượng quanh chấm (ca "review").

| Phím / chuột | Việc |
|---|---|
| Enter hoặc n | nhận HẾT khung tím còn lại, xong ảnh -> ảnh sau |
| Tab | chọn khung tím kế tiếp (viền dày) |
| y / x | nhận / bỏ khung tím đang chọn (chuột phải lên khung = bỏ) |
| kéo chuột | vẽ box mới; kéo đè lên khung tím = thay nó bằng box của bạn |
| click trái | box cỡ mặc định chỗ có quái bị sót |
| u / c | hoàn tác box cuối / xoá hết box ảnh này |
| d, Space, -> / a, <- | ảnh sau / trước (ảnh vẫn chưa xong) |
| q hoặc Esc | lưu và thoát |

Quy tắc nhanh:
- Box ôm trọn THÂN con quái (không ôm chữ tên, không ôm thanh máu). Quái đứng ngay DƯỚI bảng tên của nó.
- Chấm vàng hay nằm trên đất trống cạnh con quái (quái đã đi tiếp): kéo box lên đúng con quái, đừng Enter mù.
- Khung tím nằm trên bụi cây, hàng rào, cây, người chơi (áo trắng / hồng, có vương miện), xác nằm: bấm x.
- Mỗi orc / quái đang đứng trong ảnh đều phải có box (kể cả không phải con của ca này) — quái không box = model học
  là "nền".
- Ảnh không chắc (quái che nhau, quá tối): vẫn box những gì thấy rõ rồi Enter.
- Bộ TEST (20 % ca cuối mỗi máy) dùng để nghiệm thu: duyệt kỹ như các ảnh khác.

Sau khi duyệt xong: chạy lại `python train/hard_cases_prep.py` (không ghi đè ảnh đã duyệt, cập nhật manifest) rồi
báo để train (bước 4-5).

### 7.2 orc_v4 (29/11) — train và nghiệm thu

    python train/hard_cases_prep.py
    .venv_train\Scripts\python.exe -c "import torch; c=torch.load('train/YOLOX_outputs/orc_v3/best_ckpt.pth', weights_only=False); torch.save({'model': c['model']}, 'train/orc_v3_init.pth')"
    powershell -ExecutionPolicy Bypass -Command "& .\train\train_orc.ps1 -Epochs 40 -Name orc_v4 -Out model\yolox_tiny_blessed_orc_v4.onnx -Init '..\orc_v3_init.pth' -Train @(<11 bản ghi của orc_v3 ở 6.9>,'records_game\hard_cases\work\all\DESKTOP-6TSP63T','records_game\hard_cases\work\all\DESKTOP-G1RN30H') -Test @()" > train\train_orc_v4.log 2>&1
    (train\YOLOX) python ..\export_onnx.py -f ..\exps\orc_tiny.py -c ..\YOLOX_outputs\orc_v4\best_ckpt.pth -o ..\..\model\yolox_tiny_blessed_orc_v4_416.onnx --size 416   (và 320)
    python train/compare_models.py <cũ.onnx> <orc_v4.onnx> --map fallen_blessed --size 416 --hard records_game/hard_cases/work/all/DESKTOP-6TSP63T records_game/hard_cases/work/all/DESKTOP-G1RN30H --zone 타락한
    python train/compare_models.py <cũ.onnx> <orc_v4.onnx> --map blessed_orc   --size 416 --hard ... --zone 오크의

Chú ý: chạy train_orc.ps1 qua `powershell -Command ... > log 2>&1` (không `*>` trong PowerShell 5.1: log stderr của
YOLOX thành lỗi và script dừng). `<cũ.onnx>` cần cả file `_416` / `_320` cạnh nó.

Train: 916 ảnh / 3630 box (val 183 / 727), 40 epoch từ orc_v3, 18,8 phút, best AP val 45,1.
Bộ TEST cố định = split "test" của 2 thư mục hard case (112 ảnh, 20 % ca cuối mỗi máy, chưa từng train), đúng = tâm box
đã duyệt (điểm con trỏ không có box = không phải quái). 416, CPU 1 luồng, conf của bãi (오크의 땅 0,2 / 타락한 0,3).
Recall gần = quái trong 150 px quanh nhân vật; box sai / ảnh; ms = trung vị 1 lần detect.

| bãi (ảnh test) | model | recall gần | ngày | đêm | box sai/ảnh (ngày / đêm) | recall cả màn | ms |
|---|---|---|---|---|---|---|---|
| 타락한 (58: 16 ngày / 42 đêm) | orc_v1 | 0 % | 0 % | 0 % | 0,12 (0,00 / 0,17) | 1 % | 25 |
| | **orc_v3 (đang dùng)** | **96 %** (47) | 100 % (14) | 94 % (33) | **0,24** (0,38 / 0,19) | 87 % | 25 |
| | orc_v4 | 96 % | 100 % | 94 % | 0,26 (0,19 / 0,29) | 90 % | 25 |
| 오크의 땅 (54: 23 ngày / 31 đêm) | **orc_v1 (đang dùng)** | **83 %** (60) | 83 % (18) | 83 % (42) | **0,33** (0,61 / 0,13) | 76 % | 25 |
| | orc_v3 | 90 % | 83 % | 93 % | 0,30 (0,48 / 0,16) | 79 % | 25 |
| | orc_v4 | 82 % | 94 % | 76 % | 0,19 (0,26 / 0,13) | 73 % | 24 |

Quy tắc (recall gần TĂNG, box sai KHÔNG tăng, ms <= 1,2 lần): orc_v4 không thắng ở bãi nào -> giữ orc_v3 (타락한) và
orc_v1 (오크의 땅); không build rc12.1. orc_v4 ở conf khác (chỉ để tham khảo, chọn ngưỡng trên bộ test là thiên vị):
오크의 땅 @0,1 gần 85 % / box sai 0,26; @0,15 82 % / 0,20; 타락한 @0,2 96 % / 0,31.
orc_v4 giỏi hơn ban ngày ở 오크의 땅 (83 -> 94 %, box sai 0,61 -> 0,26) nhưng hụt orc đêm (83 -> 76 %): đợt hard case
sau cần thêm ca đêm ở 오크의 땅 (bộ này: 120 ca đêm / 376 ngày).

### 7.3 orc_v5 (04/12) — hard case máy Elf 03/12 + bộ đêm — CHỜ DUYỆT

    python train/hard_cases_prep.py          (zip 03/12 thêm 2000 ảnh; trùng md5/dHash với 29/11 bị bỏ)
    python train/hard_cases_batches.py       (đợt ~100 ảnh: zip mới trước; đêm -> ring/missed_near -> negative -> còn lại)
    python tests/label_tool.py records_game/hard_cases/work/all/DESKTOP-6TSP63T --review --only records_game/hard_cases/work/all/batches/DESKTOP-6TSP63T_b01.txt
    ... b02 .. b20 (mỗi đợt lưu vào cùng labels.json, `q` = lưu và nghỉ)

Train = dữ liệu orc_v4 (7.2) + `work/all/DESKTOP-6TSP63T` (đã duyệt) + bộ đêm 6.12 `_b1.._b3` + video 6.11 b1..b6 đã duyệt,
từ `orc_v4` (hoặc orc_v3) init. Bộ test cố định giữ nguyên 7.2 (+ test mới của zip 03/12 + đêm `_b4`), so orc_v3 /
orc_v4 bằng `train/compare_models.py`, báo recall ngày / đêm / mùa đông / orc cung thủ. Nhận orc_v5 khi: recall ĐÊM >= 90 %,
recall ngày giảm <= 1 điểm, box sai trên người chơi / xác giảm >= 50 %.
