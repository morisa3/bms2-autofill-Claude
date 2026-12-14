# 程式圖示（2026-12，v7.4.001 採用樣式 A）

| 檔案 | 內容 |
|---|---|
| `圖示樣式比較.png` | 三種樣式：大圖＋實際大小（16～64 px，淺色／深色底） |
| `樣式A_256.png` | **採用**：藍色漸層底＋白色拱橋＋水波 |
| `樣式B_256.png`、`樣式C_256.png` | 未採用 |

產生方式（向量繪製，可調整顏色或圖案後重新產生）：

```
python packaging/make_icon.py preview style/2026-12-程式圖示   # 重新產生比較圖
python packaging/make_icon.py build A                          # 寫出 packaging/app.ico（exe 圖示）與 bridgefill/ui/app_icon.png（視窗圖示）
```
