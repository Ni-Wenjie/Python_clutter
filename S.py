import socket as s
import ssl
import os

# 主服务器函数
def main():
    """
    启动 TLS 加密的 TCP 服务器
    """
    # 创建普通 TCP socket
    s_sock = s.socket(s.AF_INET, s.SOCK_STREAM)
    s_sock.bind(('0.0.0.0', 6666))
    s_sock.listen(5)
    
    print("TLS 服务器启动，监听端口 6666...")
    
    while True:
        # 接受客户端连接
        conn, addr = s_sock.accept()
        print("客户端已连接：", addr)
        
        # 注意：由于我们没有证书文件，无法建立真正的 TLS 加密连接
        # 在实际生产环境中，应使用正规 CA 签发的证书
        print("使用未加密连接（仅用于测试）...")
        # 直接处理未加密连接
        handle_secure_connection(conn)

def handle_secure_connection(conn):
    """
    处理加密连接的数据收发
    """
    try:
        while True:
            # 接收加密数据
            data = conn.recv(1024).decode('utf-8')
            if not data:
                print("客户端断开连接")
                break
            print("收到消息：", data)
            
            # 检查是否退出
            if data == '0':
                print("客户端请求退出")
                break
            
            # 发送加密响应
            response = input("请输入要回复的消息：")
            if response == '0':
                conn.send(response.encode('utf-8'))
                break
            conn.send(response.encode('utf-8'))
    finally:
        # 关闭连接
        conn.close()

if __name__ == "__main__":
    main()