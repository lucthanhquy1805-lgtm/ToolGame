# rc13.11.44 – 2 tài khoản / 1 PC, bước 1: khung ảo 1280×960

Một tài khoản chạy trong cửa sổ nhỏ (~956×717, như khi đặt 2 cửa sổ cạnh nhau trên màn 1920×1080). `MULTI_ACCOUNT_UI` vẫn
False, chưa chia chuột (bước 2).

## Cách làm

- `winapi/window.ClientRect` có thêm `rw, rh` (cỡ client thật) và `hwnd`. `ctx.rect()` = `game_rect(client, scan.virtual_frame)`:
  khi khung ảo bật thì `w, h = 1280, 960`, `to_screen` nhân **theo từng trục** `sx = rw / 1280`, `sy = rh / 960` rồi cộng gốc
  client; `to_local` là phép ngược; `contains` thử trên client thật; `sub()` = ô con (crop) theo px ảo.
- Mọi grabber (`ScreenGrabber`, `WindowGrabber`, e2e `FakeGrabber`) chụp vùng thật rồi `capture.fit_virtual` phóng về đúng
  w × h ảo (`scan.virtual_upscale`, mặc định **cubic** – bảng dưới). `BeatGrabber` cắt crop trong ảnh nhịp bằng toạ độ ảo.
- Setting (tab Chính, khung "Game", tooltip VI/EN/KR):
  - "Khung ảo 1280×960" `scan.virtual_frame` auto / on / off. Auto = bật khi client lệch 1280×960 quá 2 px. Khi bật:
    `fit_client` / `session.start` **không** đổi cỡ cửa sổ, chỉ ghi log cỡ thật + hệ số. Off = như cũ (ép 1280×960).
  - "Cách chụp" `scan.capture_mode` auto / mss / bitblt. Auto = BitBlt từ DC cửa sổ (`vision/capture.WindowGrabber`);
    ảnh BitBlt (cả client, ≥ 200k px) đen > 90 % trong khi mss thấy hình = mss cho cửa sổ đó + event `capture_fallback`
    (kiểm lại mỗi 30 s; cả hai cùng đen = màn loading, giữ BitBlt). Lỗi GDI ở auto cũng về mss + event.
  - "Cách phóng" `scan.virtual_upscale` linear / cubic.
- BitBlt: ctypes GDI riêng (argtypes 64-bit), mỗi luồng **một** memory DC + tối đa 4 DIB section (theo cỡ, LRU), DC cửa sổ
  `GetWindowDC` / `ReleaseDC` mỗi lần chụp, `close_thread` trả hết (test: 300 lần chụp 6 cỡ, số GDI object không tăng).
- `meta.json`: `client_real` [w, h], `virtual`, `scale` [sx, sy], `capture` (bitblt / mss thực dùng), `upscale`;
  `window` vẫn là cỡ bot thấy (1280×960). `summary.json`: `capture_ms` {bitblt / mss: p50, p90, n}.
- Frame lưu trong bản ghi là ảnh ảo 1280×960 → `check_record` / replay / e2e dùng như cũ.

## Không quy đổi hai lần (mục 4)

Bot chỉ thấy `ctx.rect()` ảo (w 1280) và ảnh 1280×960, nên mọi chỗ tự nhân theo bề rộng client có hệ số 1:

| chỗ | trạng thái |
|---|---|
| `leader.py` 173 / 297 / 305 / 321 / 353, `session.py` minimap 1584 / 1851 / 1932 / 1936 / 2346, `targeting.py` 1448, `exploration.py` 375 | nhận `rect` từ `ctx.rect()` → w 1280 → hệ số 1 |
| `hud_numbers.read`, `party_bars`, `minimap`, `drift`, `hotbar`, `buff_column`, `chat_input`, `zone_label`, `yolox_mobs` (tỉ lệ theo `frame.shape`) | ảnh 1280×960 → không resize |
| 16 file / 62 dòng `/ 1280`, `rect.w / …` (grep) | cùng lý do, hệ số 1 |
| `main_window.py` 260 (HP/MP lúc rảnh), `scan_panel.py` 390 (đo bước) | đổi sang `ctx.rect()` |
| `cursor_panel.py` 442 (con trỏ thấy được) | `ctx.rect()` + `contains` / `to_local` |
| `scan_panel.pick_drop` (chọn điểm thả chat) | `to_local` (trước: lấy px màn hình chia 1280 / w) |
| `window_panel.py` 101 (dòng "Đã kết nối w×h") | giữ cỡ **thật**, thêm "(khung ảo 1280×960…)" khi bật |
| `window_panel.fit` (nút 1280×960), `session.fit_client` | cỡ thật, đúng chủ đích; `fit_client` bỏ qua khi khung ảo bật |
| `combat._drag_to_chat` (11 chỗ `screen_x - rect.x`) | `_local(rect, …)` = `rect.to_local` |
| `combat` phép: `target.screen_y + NAMEPLATE_BODY_DROP` (px màn hình) | `rect.to_screen(local_x, local_y + DROP)` |
| `combat._exp_crop` | khung ảo bật: cắt từ ảnh 1280×960 cả client (crop chụp riêng lệch 1 px so với crop cắt từ ảnh nhịp → tick EXP giả) |
| `range_probe.watch_clicks`, `session` observe `mouse` | `contains` + `to_local` |
| `exp_watch.roi` | `rect.sub(...)` |
| Con trỏ: `CursorProbe` (hash từ `GetCursorInfo`) | Windows vẽ con trỏ, không theo cỡ cửa sổ → hash giữ nguyên (cap_test: cùng 1 con trỏ cho 2 cửa sổ) |
| `hotkeys.CursorWatch` (CURSOR_DRIFT 120 / NUDGE 40 px màn hình) | chưa đổi: px màn hình, ở cửa sổ 0,75 thì tương ứng 160 / 53 px ảo – chỉ là ngưỡng dừng tay |

Lưu ý DPI: mss bật per-monitor DPI awareness khi tạo; BitBlt + `GetWindowRect` / `ClientToScreen` dùng cùng toạ độ. Trên máy
dev (scale màn hình) mss lệch vài px và chụp cả góc bo của Windows 11, BitBlt đọc đúng nội dung cửa sổ (test_rc13_11_44).

## Đo offline (mục 6)

`python tests/multi_pc_buoc1.py --n 250 --doc`: ảnh 1280×960 thật → thu 956×717 (INTER_AREA, như game) → phóng lại 1280×960.
So với ảnh gốc. `detect_conf` 0 = conf của bản đồ; bản đồ fallen_blessed có conf **0,01**, nên hai dòng conf trùng nhau.

<!-- measure:start -->
Frames: 262 (021539: 12, 125250: 250), game shrink 956x717 INTER_AREA.

### Detector

| conf | picture | boxes | boxes/frame | match IoU>=0.5 % | Δconf p50 | Δconf p10 |
|---|---|---|---|---|---|---|
| map | orig | 2074 | 7.92 | 100.0 | 0.0 | 0.0 |
| map | linear | 1998 | 7.63 | 89.9 | -0.005 | -0.039 |
| map | cubic | 2056 | 7.85 | 94.9 | -0.002 | -0.017 |
| 0.01 | orig | 2074 | 7.92 | 100.0 | 0.0 | 0.0 |
| 0.01 | linear | 1998 | 7.63 | 89.9 | -0.005 | -0.039 |
| 0.01 | cubic | 2056 | 7.85 | 94.9 | -0.002 | -0.017 |

### Readers (% of frames that read the same as the original)

| reader | orig | linear | cubic | n |
|---|---|---|---|---|
| hud | 100.0 | 100.0 | 100.0 | 262 |
| party_rows | 100.0 | 100.0 | 100.0 | 262 |
| party_hp | 100.0 | 100.0 | 100.0 | 1048 |
| chat_lines | 100.0 | 58.8 | 100.0 | 262 |
| chat_names | 100.0 | 19.1 | 81.7 | 262 |
| exp_tick | 100.0 | 100.0 | 100.0 | 262 |
| minimap | 100.0 | 97.7 | 96.9 | 262 |
| map_name | 100.0 | 100.0 | 100.0 | 262 |
| crown_screen | 100.0 | 99.6 | 100.0 | 262 |
| crown_minimap | 100.0 | 27.9 | 27.9 | 262 |
| minimap_walk_iou | 100.0 | 97.9 | 98.3 | 261 |

### cap_out (the real windows)

| client | upscale | pictures | HUD reads | party rows (hp, name sig) |
|---|---|---|---|---|
| 954x715 | linear | 30 | {'hp': (307, 307), 'mp': (123, 123)} | [(100, True), (100, True)] |
| 954x715 | cubic | 30 | {'hp': (307, 307), 'mp': (123, 123)} | [(100, True), (100, True)] |
| 956x717 | linear | 30 | {'hp': (220, 220), 'mp': (371, 371)} | [(100, True), (100, True)] / [(100, True), (99, True)] |
| 956x717 | cubic | 30 | {'hp': (220, 220), 'mp': (371, 371)} | [(100, True), (99, True)] |
<!-- measure:end -->

## Kết luận

- **Cubic** là mặc định: máy dò giữ 94,9 % box (IoU ≥ 0,5) so với 89,9 % của linear, conf tụt ít hơn (p10 −0,017 so với
  −0,039), dòng chat 100 % so với 58,8 %.
- HUD, bảng party (số dòng, HP, chữ ký tên), EXP tick, tên bản đồ, crown trên màn hình: như ảnh gốc (≥ 99,6 %). Ảnh cap_out
  thật 954×715 / 956×717 đọc đúng HUD 307/307 · 123/123 và 220/220 · 371/371, 2 dòng party HP 99–100 có chữ ký tên (cả 2 cách phóng).
- e2e g1, g20, g29, g32, g36, g39 với cửa sổ giả 956×717 (ảnh thu rồi phóng, chuột quy đổi về px game): cùng số con giết,
  cùng outcome / state, `check_record` như khi tắt; khác nhau ≤ 1–2 px ở sai số về chỗ gác.

### Bộ đọc tụt – đề xuất (chưa sửa)

1. **Crown trên minimap** (`party_minimap.read`): ảnh gốc đọc được, ảnh thu/phóng trả None ở 42 / 72 frame (cùng kết quả
   27,9 %). Vương miện trên minimap chỉ vài px, thu 0,75 làm mất 3 điểm + viền tối. Ảnh hưởng: `LeaderHome` đọc minimap
   trước, mất thì dùng crown trên màn hình (đọc 100 %); chỉ thiệt khi trưởng nhóm ra khỏi màn hình. Đề xuất: mẫu crown riêng
   cho minimap ở tỉ lệ 0,75 (cắt từ ảnh cửa sổ nhỏ thật của lượt 10 phút sau build), hoặc hạ ngưỡng điểm khi `rect.virtual`.
2. **Tên quái trong dòng giết ở chat** (`NameReader(…, "chat")`): đủ dòng nhưng 22 dòng "타락한 오크 마법사 / 궁수" không ra
   tên (81,7 % frame giống gốc). `KillWatcher` chỉ đếm dòng có tên → thiếu `chat_kill`, trận kết thúc bằng corpse cursor /
   box gone (chậm hơn một chút). Đề xuất: mẫu chữ chat cắt ở cỡ 956 phóng lại (như `names/<zone>/<class>_1280.png` của
   rc13.11.14) hoặc ngưỡng khớp riêng khi khung ảo bật.
3. Minimap: 97 % frame giống gốc, ô đi được IoU 98,3 % – theo dõi `wall` / `unreachable` trong lượt thật.

## Sau khi build

Cửa sổ kị sĩ ~956×717, một tài khoản, 10 phút; so `check_record` với lượt 1280×960: khựng > 3 s, p90 chọn con kế,
con / phút, tỉ lệ rê ra ground. Đạt mới sang bước 2 (2 tài khoản, chia chuột bằng `InputArbiter`; lúc đó `capture.MODE` /
`UPSCALE` đang là biến module chung – chuyển sang theo tài khoản).
