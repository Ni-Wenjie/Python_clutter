# import email
# import smtplib

# smtp_server = 'smtp.qq.com'
# smtp_port = 465
# sender = 'n.anmeng@qq.com'
# auth_code = 'zltdgstwnjdtdcdj'
# receivers = ["2998157014@qq.com"]

# mail_content = """
# 这是一封测试邮件
# """

# message = MIMEText(mail_content, 'plain', 'utf-8')
# message['From'] = Header(sender, 'utf-8')
# message['To'] = Header(receivers[0], 'utf-8')
# message['Subject'] = Header(mail_subject, 'utf-8')

# try:
#     smtp = smtplib.SMTP_SSL(smtp_server, smtp_port)
#     smtp.login(sender, auth_code)
#     smtp.sendmail(sender, receivers, message.as_string())
#     smtp.quit()
#     print("邮件发送成功")
# except smtplib.SMTPException:
#     print("邮件发送失败")

# 首先导入必要的模块
import smtplib
from email.mime.text import MIMEText
from email.header import Header

# 配置邮件信息（请替换为你的实际信息）
sender = "n.anmeng@qq.com"  # 发件人邮箱
receivers = ["2998157014@qq.com"]  # 收件人邮箱列表
auth_code = "zltdgstwnjdtdcdj"  # 邮箱SMTP授权码（不是登录密码）
smtp_server = "smtp.qq.com"  # SMTP服务器地址（如QQ邮箱是smtp.qq.com）
smtp_port = 465  # SMTP SSL端口（QQ邮箱、163邮箱等常用465）

# 邮件内容和主题
mail_content = "这是一封测试邮件，内容为纯文本格式"
mail_subject = "Python SMTP 测试邮件"

# 构造邮件消息
message = MIMEText(mail_content, 'plain', 'utf-8')
# From头部直接使用邮箱地址形式，符合RFC标准
message['From'] = sender
# To头部直接使用邮箱地址形式，符合RFC标准
message['To'] = receivers[0]
# 邮件主题使用Header包装，支持中文
message['Subject'] = Header(mail_subject, 'utf-8')

try:
    # 连接SMTP服务器并发送邮件
    smtp = smtplib.SMTP_SSL(smtp_server, smtp_port)
    smtp.login(sender, auth_code)
    smtp.sendmail(sender, receivers, message.as_string())
    smtp.quit()
    print("邮件发送成功")
except smtplib.SMTPException as e:
    print(f"邮件发送失败：{e}")  # 增加异常详情，便于排查问题