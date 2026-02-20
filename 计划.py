from tkinter import *
from tkinter import messagebox

root = Tk() #创建根窗口

root.title("FF") #窗口表体
root.geometry("300x300+100+100") #窗口大小&位置

btn01=Button(root)
btn01["text"]="DDDD"
btn01.pack()

def d(e): #触发的所有信息存在对象e中，e就是事件对象
    messagebox.showinfo("触发成功","AAAA")

btn01.bind("<Button-1>",d) #按键绑定事件

root.mainloop() #通用组件mainloop()方法，进入事件循环
