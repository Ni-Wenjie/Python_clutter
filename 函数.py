import numpy as np
import matplotlib.pyplot as plt

# 解决中文乱码+负号显示异常（必加，完美显示负x轴）
plt.rcParams['font.sans-serif'] = ['SimHei']
plt.rcParams['axes.unicode_minus'] = False

# 核心修改：x的区间改为【-4π, 4π】，包含全部正负区间，1500个点保证图像极致平滑
x = np.linspace(-4 * np.pi, 4 * np.pi, 1500)

# 不变的核心函数表达式：y = e^cos(x) * |x·sin(x)|
y = np.exp(np.cos(x)) * np.abs(x * np.sin(x))

# 绘制图像，优化配色+线条，更美观
plt.plot(x, y, color='#2E86AB', linewidth=2.0)

# 图像美化+标注，重点：添加x=0的竖线，区分正负半轴
plt.title('函数 $y = e^{\\cos(x)} \\cdot |x \\cdot \\sin(x)|$ 的完整图像（含正负x轴）', fontsize=14)
plt.xlabel('x 轴', fontsize=12)
plt.ylabel('y 轴', fontsize=12)
plt.grid(True, linestyle='--', alpha=0.6)
plt.axvline(x=0, color='red', linestyle=':', linewidth=1.5) # 红色虚线标注y轴（x=0）

# 显示图像
plt.show()