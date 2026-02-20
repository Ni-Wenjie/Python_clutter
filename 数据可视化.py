import matplotlib.pyplot as plt
import numpy as np

# 生成数据
x = np.linspace(0, 10, 100)  # 0到10的100个点
y = np.sin(x)

# 创建画布
plt.figure(figsize=(8, 4))  # 宽8，高4

# 绘图
plt.plot(x, y, label='sin(x)', color='blue', linewidth=2)
plt.title('正弦函数曲线', fontsize=12)  # 标题
plt.xlabel('X轴', fontsize=10)        # X轴标签
plt.ylabel('Y轴', fontsize=10)        # Y轴标签
plt.legend()  # 显示图例
plt.grid(True, alpha=0.3)  # 网格线
plt.show()    # 展示图表