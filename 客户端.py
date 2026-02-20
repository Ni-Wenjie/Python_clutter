import socket

C = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
C.connect(('192.168.241.40', 3690))
C.send(b"Hello World (from client)")
data = C.recv(1024)
print(f"收到服务器数据：{data.decode('utf-8')}")
data = C.recv(1024)
print(f"收到服务器数据：{data.decode('utf-8')}")
C.close()