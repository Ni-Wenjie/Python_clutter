import socket
S = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
S.bind(('127.0.0.1', 3690))
S.listen()
print("监听ing...")

C,addr = S.accept()
data = C.recv(1024)
C.send(b'Hello World')
print(f"地址: {addr} ")
print(f"收到客户端数据：{data.decode('utf-8')}")
C.send(b'Hello World T')
S.close()
C.close()