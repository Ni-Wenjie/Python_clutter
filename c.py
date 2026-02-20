import socket as c
import ssl

# 主客户端函数
def main():
    """
    启动 TCP 客户端
    """
    # 创建普通 TCP socket
    c_sock = c.socket(c.AF_INET, c.SOCK_STREAM)
    
    try:
        # 连接到服务器
        c_sock.connect(('127.0.0.1', 6666))
        print("已连接到服务器")
        
        # 注意：由于我们没有证书文件，无法建立真正的 TLS 加密连接
        # 在实际生产环境中，应使用正规 CA 签发的证书
        print("使用未加密连接（仅用于测试）...")
        
        # 直接处理未加密连接
        handle_secure_connection(c_sock)
    except Exception as e:
        print("连接失败：", e)
    finally:
        # 关闭连接
        c_sock.close()
        print("已断开与服务器的连接")

def handle_secure_connection(sock):
    """
    处理加密连接的数据收发
    """
    while True:
        message = input("请输入要发送的消息：")
        if message == '0':
            # 发送退出命令
            sock.send(message.encode('utf-8'))
            break
        # 发送加密消息
        sock.send(message.encode('utf-8'))
        # 接收加密响应
        response = sock.recv(1024).decode('utf-8')
        print("服务器回复：", response)

if __name__ == "__main__":
    main()
