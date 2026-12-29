"""Shared geometry for the overlay and detector, independent of the OCR stack."""

# 没有本机校准时先用的默认标题位置：国服 4K（16:9）实机多次校准的结果，按窗口比例。
# 游戏界面按高度缩放、水平居中，其他宽高比按这个规律换算。猜错了也没关系：
# 识别不到就照常整块扫描，扫到三张后换成本机的校准结果。
DEFAULT_BOXES = [(0.2309, 0.3869, 0.3923, 0.4335), (0.4231, 0.3869, 0.5845, 0.4335),
                 (0.6152, 0.3869, 0.7767, 0.4335)]
# 卡距约为窗口高度的 0.342（由 DEFAULT_BOXES 在 16:9 下换算，四选一实机截图同为约 0.34）
CARD_SPACING_H = (DEFAULT_BOXES[2][0] - DEFAULT_BOXES[0][0]) / 2 * 16 / 9
