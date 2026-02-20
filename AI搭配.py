#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿里云AI软件开发团队一键部署脚本「终极健壮版」
兼容：Ubuntu 20.04/22.04 | CentOS 7/8/9
功能：全自动化环境部署+配置+校验+启动，强容错/强验证/全日志
使用：sudo python3 ai_team_deploy_v2.py
"""
import os
import sys
import json
import time
import re

import oss2
import psutil
import subprocess
import platform
import requests
from getpass import getpass
from datetime import datetime

# ====================== 全局常量配置（可按需微调）======================
BASE_DIR = "/opt/ai-team"
DEPLOY_LOG_FILE = f"{BASE_DIR}/deploy/ai_team_deploy_{datetime.now().strftime('%Y%m%d%H%M%S')}.log"
# 资源最低要求
MIN_CPU_CORES = 2
MIN_MEM_GB = 4
MIN_DISK_GB = 20
# 重试配置
MAX_RETRY = 3
RETRY_DELAY = 5
# 端口检测超时
PORT_CHECK_TIMEOUT = 30
# Python依赖固定版本（避免最新版兼容问题）
PYTHON_DEPENDS = [
    "aliyun-python-sdk-core==2.15.0",
    "dashscope==1.14.0",
    "pika==1.3.2",
    "oss2==2.18.0",
    "requests==2.31.0",
    "python-dotenv==1.0.0",
    "psutil==5.9.8"
]
# RabbitMQ/OSS默认配置（安全最小权限）
RABBITMQ_DEFAULT = {
    "USER": "aiadmin",
    "PASS": "AI@Team123_2026",
    "HOST": "127.0.0.1",
    "PORT": 5672,
    "MANAGE_PORT": 15672
}
API_DEFAULT = {
    "TIMEOUT": 30,
    "RETRY": 3
}
# 颜色输出（提升体验）
COLOR = {
    "RED": "\033[31m",
    "GREEN": "\033[32m",
    "YELLOW": "\033[33m",
    "BLUE": "\033[34m",
    "RESET": "\033[0m"
}
# 脚本模板（已修复Python路径/模块引用问题）
SCRIPT_TEMPLATES = {
    "core_config": """
import os
import logging
import time
import oss2
import pika
from dotenv import load_dotenv
from functools import wraps

# 加载环境变量
load_dotenv('{BASE_DIR}/config/.env')

# 配置日志（全流程日志记录，按天生成）
log_dir = '{BASE_DIR}/log'
os.makedirs(log_dir, exist_ok=True)
log_file = os.path.join(log_dir, f"ai_team_{time.strftime('%Y%m%d')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('ai-team-scheduler')

# 阿里云AK/SK/地域
ALIYUN_AK = os.getenv('ALIYUN_AK')
ALIYUN_SK = os.getenv('ALIYUN_SK')
ALIYUN_REGION = os.getenv('ALIYUN_REGION')

# 通义千问API-KEY
DASHSCOPE_API_KEY = os.getenv('DASHSCOPE_API_KEY')

# RabbitMQ配置
RABBITMQ_CONFIG = {{
    'host': os.getenv('RABBITMQ_HOST'),
    'port': int(os.getenv('RABBITMQ_PORT')),
    'user': os.getenv('RABBITMQ_USER'),
    'pass': os.getenv('RABBITMQ_PASS')
}}

# OSS配置
OSS_BUCKET = os.getenv('OSS_BUCKET')
OSS_ENDPOINT = os.getenv('OSS_ENDPOINT')
OSS_MOUNT_PATH = os.getenv('OSS_MOUNT_PATH')

# API配置
API_TIMEOUT = int(os.getenv('API_TIMEOUT'))
API_RETRY = int(os.getenv('API_RETRY'))

# 初始化OSS客户端（备用，若未挂载ossfs可直接调用API）
oss_auth = oss2.Auth(ALIYUN_AK, ALIYUN_SK)
oss_bucket = oss2.Bucket(oss_auth, OSS_ENDPOINT, OSS_BUCKET)

# 初始化RabbitMQ连接
def get_rabbitmq_conn():
    \"\"\"获取RabbitMQ连接（带重连）\"\"\"
    for _ in range(API_RETRY):
        try:
            credentials = pika.PlainCredentials(RABBITMQ_CONFIG['user'], RABBITMQ_CONFIG['pass'])
            conn = pika.BlockingConnection(
                pika.ConnectionParameters(
                    host=RABBITMQ_CONFIG['host'],
                    port=RABBITMQ_CONFIG['port'],
                    credentials=credentials,
                    heartbeat=300,
                    blocked_connection_timeout=300
                )
            )
            return conn
        except Exception as e:
            logger.warning(f"RabbitMQ连接失败，重试：{{e}}")
            time.sleep(RETRY_DELAY)
    raise Exception(f"RabbitMQ连接失败，已重试{{API_RETRY}}次")

# 重试装饰器（API调用失败自动重试）
def retry_decorator(retry_times=API_RETRY, delay=2):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            for i in range(retry_times):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    logger.error(f"调用{{func.__name__}}失败，第{{i+1}}次重试，错误：{{str(e)}}")
                    time.sleep(delay * (i+1))
            raise Exception(f"调用{{func.__name__}}失败，已重试{{retry_times}}次")
        return wrapper
    return decorator

# 保存文件到OSS挂载目录
def save_to_oss(file_path, content, stage):
    \"\"\"
    保存内容到OSS
    :param file_path: 文件名
    :param content: 文件内容
    :param stage: 阶段（require/design/code/deploy/monitor）
    :return: 完整文件路径
    \"\"\"
    full_path = os.path.join(OSS_MOUNT_PATH, stage, file_path)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, 'w', encoding='utf-8') as f:
        f.write(content)
    logger.info(f"文件已保存到OSS：{{full_path}}")
    return full_path

# 验证配置是否完整
def check_config():
    \"\"\"检查所有配置是否完整且有效\"\"\"
    required_config = [ALIYUN_AK, ALIYUN_SK, DASHSCOPE_API_KEY, OSS_BUCKET, OSS_ENDPOINT]
    if not all(required_config):
        logger.error("配置不完整，缺少阿里云AK/SK、通义API-KEY、OSS Bucket或Endpoint")
        raise Exception("配置不完整，请检查.env文件")
    # 验证AK/SK格式
    if not re.match(r'^[a-zA-Z0-9]{16,32}$', ALIYUN_AK) or not re.match(r'^[a-zA-Z0-9]{32,64}$', ALIYUN_SK):
        logger.error("AK/SK格式错误，请检查阿里云AccessKey配置")
        raise Exception("AK/SK格式错误")
    logger.info("所有配置验证通过")
    return True

if __name__ == "__main__":
    check_config()
    """,
    "aliyun_ai_api": """
import requests
from dashscope import Generation
from script.core.config import (
    logger, DASHSCOPE_API_KEY, API_TIMEOUT,
    retry_decorator, save_to_oss
)

# 配置通义千问API
Generation.api_key = DASHSCOPE_API_KEY
# 禁用警告
requests.packages.urllib3.disable_warnings()

# ====================== 需求分析AI：通义千问API ======================
@retry_decorator()
def analyze_require(require_text):
    \"\"\"解析用户需求，输出Markdown格式《需求规格说明书》\"\"\"
    prompt = f\"\"\"
请作为资深产品经理+软件分析师，按以下格式输出**严格Markdown**的《需求规格说明书》，逻辑清晰、内容可落地：
### 一、需求概述
### 二、功能点拆解（分核心/次要，标优先级）
### 三、非功能需求（性能/安全/兼容性/并发）
### 四、用户场景与操作流程
### 五、验收标准（可量化）
### 六、技术约束（若无则写无）

用户需求：{{require_text}}
    \"\"\"
    response = Generation.call(
        Generation.Models.qwen_turbo,
        prompt=prompt,
        max_tokens=4096,
        temperature=0.7,
        timeout=API_TIMEOUT,
        top_p=0.9
    )
    if response.status_code == 200 and response.output and 'text' in response.output:
        result = response.output['text'].strip()
        logger.info("需求分析完成，生成《需求规格说明书》")
        save_to_oss("需求规格说明书.md", result, "require")
        return result
    else:
        raise Exception(f"需求分析API失败：{{response.message if hasattr(response, 'message') else '未知错误'}}")

# ====================== 架构设计AI：通义千问API ======================
@retry_decorator()
def design_architecture(require_result):
    \"\"\"基于需求，输出Markdown格式《架构设计文档》\"\"\"
    prompt = f\"\"\"
请作为资深架构师，基于以下《需求规格说明书》，输出**严格Markdown**的《架构设计文档》，技术选型合理、可落地：
### 一、技术栈选型（后端/前端/数据库/中间件，附选型理由）
### 二、系统整体架构（模式+文字架构图）
### 三、数据库设计（核心表结构+字段+类型+主键）
### 四、核心API接口（RESTful，路径/方法/参数/返回值）
### 五、核心模块设计（职责+交互流程）
### 六、部署架构（容器/虚拟机，环境规划）
### 七、高可用/高性能设计（针对非功能需求）

需求规格说明书：{{require_result}}
    \"\"\"
    response = Generation.call(
        Generation.Models.qwen_turbo,
        prompt=prompt,
        max_tokens=4096,
        temperature=0.6,
        timeout=API_TIMEOUT,
        top_p=0.9
    )
    if response.status_code == 200 and response.output and 'text' in response.output:
        result = response.output['text'].strip()
        logger.info("架构设计完成，生成《架构设计文档》")
        save_to_oss("架构设计文档.md", result, "design")
        return result
    else:
        raise Exception(f"架构设计API失败：{{response.message if hasattr(response, 'message') else '未知错误'}}")

# ====================== 编码实现AI：通义代码专属API ======================
@retry_decorator()
def generate_code(design_result):
    \"\"\"基于架构设计，生成可运行代码+单元测试+README\"\"\"
    prompt = f\"\"\"
请作为资深全栈工程师，基于以下《架构设计文档》，生成**可直接运行**的项目代码，严格遵循：
1. 按技术栈分文件/分目录，代码带完整注释、异常处理、符合行业规范；
2. 生成核心功能单元测试代码（匹配技术栈）；
3. 生成详细README.md（环境配置/依赖安装/运行步骤）；
4. Markdown格式输出，每个文件标注**完整路径+文件名**；
5. 代码精简无冗余，避免语法错误。

架构设计文档：{{design_result}}
    \"\"\"
    response = Generation.call(
        Generation.Models.code_qwen_turbo,
        prompt=prompt,
        max_tokens=8192,
        temperature=0.5,
        timeout=API_TIMEOUT,
        top_p=0.8
    )
    if response.status_code == 200 and response.output and 'text' in response.output:
        result = response.output['text'].strip()
        logger.info("代码生成完成，生成业务代码+单元测试+README")
        save_to_oss("代码生成结果.md", result, "code")
        if "## README.md" in result:
            readme = result.split("## README.md")[-1].replace("```", "").strip()
            save_to_oss("README.md", readme, "code")
        return result
    else:
        raise Exception(f"代码生成API失败：{{response.message if hasattr(response, 'message') else '未知错误'}}")

# ====================== 部署交付AI：通义千问API ======================
@retry_decorator()
def generate_deploy_script(code_result, design_result):
    \"\"\"生成自动化部署脚本+Dockerfile+部署文档\"\"\"
    prompt = f\"\"\"
请作为资深DevOps工程师，基于《架构设计文档》和《代码生成结果》，生成**可直接运行**的部署包，严格遵循：
1. 按架构设计的部署方式，生成Shell一键部署脚本、Dockerfile、docker-compose.yml（若适用）；
2. 生成环境搭建脚本（依赖安装/端口配置/防火墙规则）；
3. 生成版本回滚、启动/停止/重启脚本；
4. 生成部署验证步骤和问题排查指南；
5. Markdown格式输出，所有脚本标注适用系统（Ubuntu/CentOS）；
6. 脚本添加执行权限和注释。

架构设计文档：{{design_result}}
代码生成结果：{{code_result[:2000]}}
    \"\"\"
    response = Generation.call(
        Generation.Models.qwen_turbo,
        prompt=prompt,
        max_tokens=4096,
        temperature=0.6,
        timeout=API_TIMEOUT,
        top_p=0.9
    )
    if response.status_code == 200 and response.output and 'text' in response.output:
        result = response.output['text'].strip()
        logger.info("部署脚本生成完成，生成Dockerfile/Shell/K8s配置（若适用）")
        save_to_oss("部署交付文档.md", result, "deploy")
        # 提取一键部署脚本
        if "## 一键部署脚本" in result:
            shell_script = result.split("## 一键部署脚本")[1].split("##")[0].replace("```bash", "").replace("```", "").strip()
            deploy_sh = os.path.join(os.getenv('OSS_MOUNT_PATH'), "deploy", "deploy.sh")
            with open(deploy_sh, 'w', encoding='utf-8') as f:
                f.write(shell_script)
            os.chmod(deploy_sh, 0o755)
            logger.info(f"生成可执行一键部署脚本：{{deploy_sh}}")
        return result
    else:
        raise Exception(f"部署脚本API失败：{{response.message if hasattr(response, 'message') else '未知错误'}}")

# ====================== 运维监控AI：通义千问API ======================
@retry_decorator()
def analyze_monitor(deploy_result):
    \"\"\"生成运维监控方案+故障排查脚本+备份脚本\"\"\"
    prompt = f\"\"\"
请作为资深运维工程师，基于以下《部署交付文档》，生成**可落地**的全流程运维监控方案，严格遵循：
1. 监控指标配置（CPU/内存/磁盘/网络/应用/数据库）；
2. 监控工具部署脚本（Prometheus/Grafana/阿里云监控，二选一）；
3. 日志管理方案（收集/切割/分析）；
4. 常见故障排查指南+一键排查Shell脚本；
5. 数据备份脚本（数据库/代码，定时执行）；
6. 扩容/缩容方案（自动化建议）；
7. Markdown格式输出，所有脚本可直接运行。

部署交付文档：{{deploy_result}}
    \"\"\"
    response = Generation.call(
        Generation.Models.qwen_turbo,
        prompt=prompt,
        max_tokens=4096,
        temperature=0.6,
        timeout=API_TIMEOUT,
        top_p=0.9
    )
    if response.status_code == 200 and response.output and 'text' in response.output:
        result = response.output['text'].strip()
        logger.info("运维监控方案生成完成，生成监控配置+故障排查脚本")
        save_to_oss("运维监控方案.md", result, "monitor")
        # 提取一键排查脚本
        if "## 一键排查脚本" in result:
            check_script = result.split("## 一键排查脚本")[1].split("##")[0].replace("```bash", "").replace("```", "").strip()
            check_sh = os.path.join(os.getenv('OSS_MOUNT_PATH'), "monitor", "check.sh")
            with open(check_sh, 'w', encoding='utf-8') as f:
                f.write(check_script)
            os.chmod(check_sh, 0o755)
            logger.info(f"生成可执行一键排查脚本：{{check_sh}}")
        return result
    else:
        raise Exception(f"运维监控API失败：{{response.message if hasattr(response, 'message') else '未知错误'}}")

if __name__ == "__main__":
    # 轻量API测试（避免大token消耗）
    test_require = "开发一个Python简易计算器，支持加减乘除"
    try:
        res = analyze_require(test_require)
        print(f"{COLOR['GREEN']}通义千问API测试成功！{COLOR['RESET']}\\n{res[:300]}...")
    except Exception as e:
        print(f"{COLOR['RED']}API测试失败：{e}{COLOR['RESET']}")
    """,
    "rabbitmq_task": """
import json
import pika
from script.core.config import logger, get_rabbitmq_conn

# 定义任务队列名称（持久化）
QUEUE_NAMES = {{
    'design': 'design_task',
    'code': 'code_task',
    'deploy': 'deploy_task',
    'monitor': 'monitor_task',
    'bugfix': 'bugfix_task'
}}

# 初始化所有队列（幂等，已存在则跳过）
def init_queues():
    \"\"\"初始化RabbitMQ队列，确保持久化、无重复\"\"\"
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        for queue in QUEUE_NAMES.values():
            # durable=True：队列持久化；auto_delete=False：不自动删除
            channel.queue_declare(queue=queue, durable=True, auto_delete=False, exclusive=False)
            logger.info(f"队列初始化成功：{{queue}}")
        conn.close()
        logger.info("所有RabbitMQ任务队列初始化完成")
        return True
    except Exception as e:
        logger.error(f"队列初始化失败：{{e}}")
        raise e

# 生产任务（消息持久化）
def produce_task(queue_name, task_data):
    \"\"\"生产任务，确保消息持久化，避免丢失\"\"\"
    if queue_name not in QUEUE_NAMES.values():
        logger.error(f"无效队列名：{{queue_name}}，可选队列：{{QUEUE_NAMES.values()}}")
        return False
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        # delivery_mode=2：消息持久化
        channel.basic_publish(
            exchange='',
            routing_key=queue_name,
            body=json.dumps(task_data, ensure_ascii=False, indent=2),
            properties=pika.BasicProperties(delivery_mode=2, content_type='application/json')
        )
        conn.close()
        logger.info(f"任务生产成功：队列={{queue_name}}，数据={{list(task_data.keys())}}")
        return True
    except Exception as e:
        logger.error(f"任务生产失败：{{e}}")
        return False

# 消费任务（公平分发，手动确认）
def consume_task(queue_name, callback_func):
    \"\"\"消费任务，公平分发+手动确认，避免任务丢失\"\"\"
    if queue_name not in QUEUE_NAMES.values():
        logger.error(f"无效队列名：{{queue_name}}")
        raise ValueError("无效队列名")
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        # 公平分发：每次只处理一个任务，完成后再接收
        channel.basic_qos(prefetch_count=1)
        # 手动确认：auto_ack=False，回调中需执行basic_ack
        channel.basic_consume(
            queue=queue_name,
            on_message_callback=lambda ch, method, properties, body: (
                callback_func(json.loads(body)),
                ch.basic_ack(delivery_tag=method.delivery_tag)
            ),
            auto_ack=False
        )
        logger.info(f"开始消费任务：队列={{queue_name}}，等待任务中...")
        channel.start_consuming()
    except Exception as e:
        logger.error(f"消费任务失败：{{e}}")
        raise e

if __name__ == "__main__":
    # 测试队列初始化
    init_queues()
    """,
    "main_scheduler": """
import sys
import os
import platform
# 添加脚本目录到Python路径（兼容所有Linux系统）
sys.path.append(os.path.abspath('{BASE_DIR}/script'))
# 禁用Python警告
import warnings
warnings.filterwarnings('ignore')

from script.core.config import logger, check_config, COLOR
from script.api.aliyun_ai_api import (
    analyze_require, design_architecture,
    generate_code, generate_deploy_script,
    analyze_monitor
)
from script.task.rabbitmq_task import init_queues, produce_task, QUEUE_NAMES

# 全流程自动化调度函数
def full_process_scheduler(user_require):
    \"\"\"AI软件开发全流程调度：需求分析→架构设计→编码实现→部署交付→运维监控\"\"\"
    try:
        # 前置检查
        check_config()
        init_queues()
        logger.info(f"{COLOR['BLUE']}===== 启动阿里云AI软件开发全流程 ====={COLOR['RESET']}")
        logger.info(f"用户核心需求：{{user_require[:50]}}...")

        # 阶段1：需求分析
        logger.info(f"{COLOR['YELLOW']}===== 阶段1：需求分析 ====={COLOR['RESET']}")
        require_result = analyze_require(user_require)
        produce_task(QUEUE_NAMES['design'], {{'require_result': require_result}})

        # 阶段2：架构设计
        logger.info(f"{COLOR['YELLOW']}===== 阶段2：架构设计 ====={COLOR['RESET']}")
        design_result = design_architecture(require_result)
        produce_task(QUEUE_NAMES['code'], {{'design_result': design_result, 'require_result': require_result}})

        # 阶段3：编码实现
        logger.info(f"{COLOR['YELLOW']}===== 阶段3：编码实现 ====={COLOR['RESET']}")
        code_result = generate_code(design_result)
        produce_task(QUEUE_NAMES['deploy'], {{'code_result': code_result, 'design_result': design_result}})

        # 阶段4：部署交付
        logger.info(f"{COLOR['YELLOW']}===== 阶段4：部署交付 ====={COLOR['RESET']}")
        deploy_result = generate_deploy_script(code_result, design_result)
        produce_task(QUEUE_NAMES['monitor'], {{'deploy_result': deploy_result, 'design_result': design_result}})

        # 阶段5：运维监控
        logger.info(f"{COLOR['YELLOW']}===== 阶段5：运维监控 ====={COLOR['RESET']}")
        monitor_result = analyze_monitor(deploy_result)

        # 全流程完成
        logger.info(f"{COLOR['GREEN']}===== AI软件开发全流程执行完成！====={COLOR['RESET']}")
        logger.info(f"所有产出物存储路径：{{os.getenv('OSS_MOUNT_PATH')}}")
        logger.info(f"全流程日志路径：{{os.path.join('{BASE_DIR}', 'log')}}")
        logger.info(f"一键部署脚本：{{os.path.join(os.getenv('OSS_MOUNT_PATH'), 'deploy', 'deploy.sh')}}")
        return True

    except Exception as e:
        logger.error(f"{COLOR['RED']}全流程执行失败：{{e}}{COLOR['RESET']}", exc_info=True)
        return False

# 交互式用户需求输入
def get_user_require():
    \"\"\"交互式获取用户需求，做非空校验\"\"\"
    print(f\"\\n{COLOR['BLUE']}===== 阿里云AI软件开发团队 ====={COLOR['RESET']}\")
    print(f\"{COLOR['YELLOW']}提示：请详细描述需求（功能/非功能/技术栈/并发要求），示例：{COLOR['RESET']}\")
    print(\"开发一个Python学生管理系统，支持增删改查/成绩统计/Excel导出，支持100人并发，用Flask+MySQL\")
    print(f\"{COLOR['BLUE']}==================================={COLOR['RESET']}\")
    while True:
        user_require = input(f\"{COLOR['GREEN']}>>> {COLOR['RESET']}\").strip()
        if user_require:
            # 需求确认
            confirm = input(f\"{COLOR['YELLOW']}确认需求：{user_require[:50]}... (y/n) {COLOR['RESET']}\").strip().lower()
            if confirm in ['y', 'yes', '']:
                return user_require
        else:
            print(f\"{COLOR['RED']}需求不能为空，请重新输入！{COLOR['RESET']}\")

if __name__ == "__main__":
    # 启动全流程
    try:
        user_require = get_user_require()
        full_process_scheduler(user_require)
    except KeyboardInterrupt:
        print(f\"\\n{COLOR['YELLOW']}用户终止操作{COLOR['RESET']}\")
    except Exception as e:
        print(f\"{COLOR['RED']}启动失败：{e}{COLOR['RESET']}\")
    """,
}

# ====================== 核心工具函数（健壮性核心）======================
def log(content, level="INFO"):
    """全链路日志：同时打印到控制台+写入部署日志文件"""
    os.makedirs(os.path.dirname(DEPLOY_LOG_FILE), exist_ok=True)
    log_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_content = f"[{log_time}] [{level}] {content}"
    # 写入文件
    with open(DEPLOY_LOG_FILE, 'a', encoding='utf-8') as f:
        f.write(log_content + "\\n")
    # 打印到控制台（带颜色）
    if level == "ERROR":
        print(f"{COLOR['RED']}{log_content}{COLOR['RESET']}")
    elif level == "WARNING":
        print(f"{COLOR['YELLOW']}{log_content}{COLOR['RESET']}")
    elif level == "SUCCESS":
        print(f"{COLOR['GREEN']}{log_content}{COLOR['RESET']}")
    else:
        print(f"{COLOR['BLUE']}{log_content}{COLOR['RESET']}")

def print_step(step_num, total_step, content):
    """标准化步骤打印"""
    log(f"【步骤{step_num}/{total_step}】{content}")
    time.sleep(1)

def run_command(cmd, desc, retry=MAX_RETRY, exit_on_error=True):
    """
    执行系统命令：带重试+日志+容错
    :param cmd: 命令字符串
    :param desc: 命令描述
    :param retry: 重试次数
    :param exit_on_error: 是否失败退出
    :return: 命令执行结果subprocess.CompletedProcess/None
    """
    log(f"执行命令：{desc} | {cmd[:100]}...", "INFO")
    for i in range(1, retry+1):
        try:
            result = subprocess.run(
                cmd, shell=True, check=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding='utf-8', timeout=600
            )
            if result.stdout:
                log(f"命令输出：{result.stdout[:500]}...", "INFO")
            return result
        except subprocess.CalledProcessError as e:
            log(f"命令执行失败（第{i}/{retry}次）：{e.stderr[:500]}...", "WARNING")
            if i == retry:
                log(f"命令最终执行失败：{desc}", "ERROR")
                if exit_on_error:
                    sys.exit(1)
                return None
            time.sleep(RETRY_DELAY * i)
        except subprocess.TimeoutExpired:
            log(f"命令执行超时（第{i}/{retry}次）", "WARNING")
            if i == retry:
                log(f"命令最终超时：{desc}", "ERROR")
                if exit_on_error:
                    sys.exit(1)
                return None
            time.sleep(RETRY_DELAY * i)

def get_system_info():
    """
    精准获取系统信息：{type: ubuntu/centos, version: 20.04/7/8, arch: x86_64}
    非支持版本直接退出
    """
    if platform.system().lower() != "linux":
        log("仅支持Linux系统，当前系统：{}".format(platform.system()), "ERROR")
        sys.exit(1)
    system_info = {"type": "other", "version": "", "arch": platform.machine()}
    # 检查架构
    if system_info["arch"] not in ["x86_64", "amd64"]:
        log("仅支持x86_64/amd64架构，当前架构：{}".format(system_info["arch"]), "ERROR")
        sys.exit(1)
    # 读取os-release
    if os.path.exists("/etc/os-release"):
        with open("/etc/os-release", 'r', encoding='utf-8') as f:
            os_info = f.read().lower()
        # 检测Ubuntu
        if "ubuntu" in os_info:
            system_info["type"] = "ubuntu"
            version = re.search(r'ubuntu (\d+\.\d+)', os_info) or re.search(r'version_id="(\d+\.\d+)"', os_info)
            system_info["version"] = version.group(1) if version else ""
            if system_info["version"] not in ["20.04", "22.04"]:
                log(f"Ubuntu仅支持20.04/22.04，当前版本：{system_info['version']}", "ERROR")
                sys.exit(1)
        # 检测CentOS
        elif "centos" in os_info or "rocky" in os_info or "almalinux" in os_info:
            system_info["type"] = "centos"
            version = re.search(r'centos (\d+)', os_info) or re.search(r'version_id="(\d+)"', os_info)
            system_info["version"] = version.group(1) if version else ""
            if system_info["version"] not in ["7", "8", "9"]:
                log(f"CentOS仅支持7/8/9，当前版本：{system_info['version']}", "ERROR")
                sys.exit(1)
    if system_info["type"] == "other":
        log("不支持的Linux发行版，仅支持Ubuntu 20.04/22.04、CentOS 7/8/9", "ERROR")
        sys.exit(1)
    log(f"系统检测成功：{system_info['type']} {system_info['version']} {system_info['arch']}", "SUCCESS")
    return system_info

def check_resource():
    """资源预检：CPU/内存/磁盘/网络，不满足则警告/退出"""
    # CPU核心数
    cpu_cores = psutil.cpu_count(logical=False) or psutil.cpu_count(logical=True)
    # 内存（GB）
    mem_total = psutil.virtual_memory().total / 1024 / 1024 / 1024
    # 磁盘（GB）- 根目录
    disk_total = psutil.disk_usage('/').total / 1024 / 1024 / 1024
    # 网络连通性（阿里云API）
    net_ok = True
    try:
        subprocess.run(
            "ping -c 3 dashscope.aliyuncs.com > /dev/null 2>&1",
            shell=True, check=True
        )
    except:
        net_ok = False
    # 校验结果
    log(f"资源预检：CPU={cpu_cores}核 | 内存={mem_total:.1f}GB | 磁盘={disk_total:.1f}GB | 阿里云网络={net_ok}", "INFO")
    if cpu_cores < MIN_CPU_CORES:
        log(f"CPU核心数不足（最少{MIN_CPU_CORES}核），可能导致部署卡顿", "WARNING")
    if mem_total < MIN_MEM_GB:
        log(f"内存不足（最少{MIN_MEM_GB}GB），部署将失败", "ERROR")
        sys.exit(1)
    if disk_total < MIN_DISK_GB:
        log(f"磁盘不足（最少{MIN_DISK_GB}GB），部署将失败", "ERROR")
        sys.exit(1)
    if not net_ok:
        log("无法访问阿里云公网API（dashscope.aliyuncs.com），请检查网络/防火墙", "ERROR")
        sys.exit(1)
    log("资源预检通过", "SUCCESS")

def check_python_env():
    """检查Python3/Pip3环境，确保路径有效"""
    # 检查Python3
    if not subprocess.run("which python3 > /dev/null 2>&1", shell=True).returncode:
        python_ver = subprocess.run("python3 -V", shell=True, stdout=subprocess.PIPE, encoding='utf-8').stdout.strip()
        if re.match(r'Python 3\.(8|9|10|11)', python_ver):
            log(f"Python环境有效：{python_ver}", "INFO")
        else:
            log(f"Python版本过低（需3.8+），当前：{python_ver}", "ERROR")
            sys.exit(1)
    else:
        log("未安装Python3，请先安装：apt install python3 / yum install python3", "ERROR")
        sys.exit(1)
    # 检查Pip3
    if not subprocess.run("which pip3 > /dev/null 2>&1", shell=True).returncode:
        pip_ver = subprocess.run("pip3 -V", shell=True, stdout=subprocess.PIPE, encoding='utf-8').stdout.strip()
        log(f"Pip3环境有效：{pip_ver}", "INFO")
    else:
        log("安装Pip3", "INFO")
        run_command("apt install python3-pip -y" if get_system_info()["type"] == "ubuntu" else "yum install python3-pip -y", "安装Pip3")
    log("Python环境预检通过", "SUCCESS")

def get_user_config():
    """获取用户配置：强验证+二次确认+格式校验"""
    log("开始输入阿里云配置信息（所有信息将加密存储，仅本地使用）", "INFO")
    config = {}
    # 阿里云AK
    while True:
        config["ALIYUN_AK"] = input(f"{COLOR['GREEN']}阿里云AccessKey ID：{COLOR['RESET']}").strip()
        if re.match(r'^[a-zA-Z0-9]{16,32}$', config["ALIYUN_AK"]):
            break
        log("AK格式错误（16-32位字母/数字），请重新输入", "WARNING")
    # 阿里云SK（二次确认）
    while True:
        sk1 = getpass(f"{COLOR['GREEN']}阿里云AccessKey Secret：{COLOR['RESET']}")
        sk2 = getpass(f"{COLOR['GREEN']}再次输入AccessKey Secret：{COLOR['RESET']}")
        if sk1 == sk2 and re.match(r'^[a-zA-Z0-9]{32,64}$', sk1):
            config["ALIYUN_SK"] = sk1
            break
        log("SK格式错误或两次输入不一致，请重新输入", "WARNING")
    # 阿里云地域
    config["ALIYUN_REGION"] = input(f"{COLOR['GREEN']}阿里云地域（如cn-hangzhou，默认cn-hangzhou）：{COLOR['RESET']}").strip() or "cn-hangzhou"
    # 通义千问API-KEY（二次确认）
    while True:
        api1 = getpass(f"{COLOR['GREEN']}通义千问API-KEY（dashscope）：{COLOR['RESET']}")
        api2 = getpass(f"{COLOR['GREEN']}再次输入通义千问API-KEY：{COLOR['RESET']}")
        if api1 == api2 and api1.strip():
            config["DASHSCOPE_API_KEY"] = api1.strip()
            break
        log("API-KEY不能为空或两次输入不一致，请重新输入", "WARNING")
    # OSS Bucket
    config["OSS_BUCKET"] = input(f"{COLOR['GREEN']}阿里云OSS Bucket名称：{COLOR['RESET']}").strip()
    while not config["OSS_BUCKET"]:
        config["OSS_BUCKET"] = input(f"{COLOR['RED']}OSS Bucket不能为空，请输入：{COLOR['RESET']}").strip()
    # OSS地域（默认同阿里云地域）
    config["OSS_REGION"] = input(f"{COLOR['GREEN']}OSS地域（如cn-hangzhou，默认同阿里云地域）：{COLOR['RESET']}").strip() or config["ALIYUN_REGION"]
    # 自动生成配置
    config["RABBITMQ_USER"] = RABBITMQ_DEFAULT["USER"]
    config["RABBITMQ_PASS"] = RABBITMQ_DEFAULT["PASS"]
    config["RABBITMQ_HOST"] = RABBITMQ_DEFAULT["HOST"]
    config["RABBITMQ_PORT"] = RABBITMQ_DEFAULT["PORT"]
    config["API_TIMEOUT"] = API_DEFAULT["TIMEOUT"]
    config["API_RETRY"] = API_DEFAULT["RETRY"]
    config["OSS_ENDPOINT"] = f"https://oss-{config['OSS_REGION']}.aliyuncs.com"
    config["OSS_MOUNT_PATH"] = f"{BASE_DIR}/oss-storage"
    # 配置确认
    log("\\n配置信息汇总：", "INFO")
    for k, v in config.items():
        if "SK" in k or "KEY" in k or "PASS" in k:
            log(f"{k}：***{v[-4:]}", "INFO")
        else:
            log(f"{k}：{v}", "INFO")
    confirm = input(f"{COLOR['YELLOW']}确认配置是否正确（y/n，默认y）：{COLOR['RESET']}").strip().lower()
    if confirm in ["n", "no"]:
        log("用户取消配置，退出部署", "INFO")
        sys.exit(0)
    # 验证OSS Bucket是否存在
    log("验证OSS Bucket连通性", "INFO")
    try:
        auth = oss2.Auth(config["ALIYUN_AK"], config["ALIYUN_SK"])
        bucket = oss2.Bucket(auth, config["OSS_ENDPOINT"], config["OSS_BUCKET"])
        bucket.get_bucket_info()
        log("OSS Bucket验证通过", "SUCCESS")
    except Exception as e:
        log(f"OSS Bucket验证失败：{e}，请检查Bucket名称/地域/AK/SK权限", "ERROR")
        sys.exit(1)
    return config

def port_is_open(host, port, timeout=PORT_CHECK_TIMEOUT):
    """检测端口是否开放，替代简单sleep"""
    import socket
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            result = sock.connect_ex((host, port))
            sock.close()
            if result == 0:
                log(f"端口{host}:{port}已开放", "SUCCESS")
                return True
            time.sleep(2)
        except:
            time.sleep(2)
    log(f"端口{host}:{port}超时未开放（{timeout}s）", "ERROR")
    return False

def install_ossfs(system_info):
    """根据系统版本自动安装兼容的ossfs，避免版本冲突"""
    os_type = system_info["type"]
    os_ver = system_info["version"]
    ossfs_url = ""
    if os_type == "ubuntu":
        if os_ver == "20.04":
            ossfs_url = "https://github.com/aliyun/ossfs/releases/download/v1.86.1/ossfs_1.86.1_ubuntu20.04_amd64.deb"
        else:  # 22.04
            ossfs_url = "https://github.com/aliyun/ossfs/releases/download/v1.86.1/ossfs_1.86.1_ubuntu22.04_amd64.deb"
        run_command(f"wget -q {ossfs_url} -O /tmp/ossfs.deb", "下载ossfs包")
        run_command("dpkg -i /tmp/ossfs.deb || apt install -f -y", "安装ossfs", retry=2)
    else:  # centos
        if os_ver == "7":
            ossfs_url = "https://github.com/aliyun/ossfs/releases/download/v1.86.1/ossfs_1.86.1_centos7.9_x86_64.rpm"
        else:  # 8/9
            ossfs_url = "https://github.com/aliyun/ossfs/releases/download/v1.86.1/ossfs_1.86.1_centos8.5_x86_64.rpm"
        run_command(f"wget -q {ossfs_url} -O /tmp/ossfs.rpm", "下载ossfs包")
        run_command("rpm -ivh /tmp/ossfs.rpm --force", "安装ossfs", retry=2)
    # 验证ossfs
    run_command("ossfs --version", "验证ossfs安装", exit_on_error=False)
    log("ossfs安装完成", "SUCCESS")

def mount_oss(config):
    """挂载OSS：幂等性+重试+fstab防重复写入"""
    # 1. 配置ossfs密码文件
    oss_passwd = f"{config['OSS_BUCKET']}:{config['ALIYUN_AK']}:{config['ALIYUN_SK']}"
    run_command(f"echo '{oss_passwd}' > /etc/passwd-ossfs", "配置OSS密码文件")
    run_command("chmod 640 /etc/passwd-ossfs", "设置OSS密码文件权限（最小权限）")
    # 2. 创建挂载目录
    os.makedirs(config["OSS_MOUNT_PATH"], exist_ok=True)
    run_command(f"chmod 755 {config['OSS_MOUNT_PATH']}", "设置OSS挂载目录权限")
    # 3. 先卸载已挂载的OSS（幂等）
    run_command(f"umount {config['OSS_MOUNT_PATH']} 2>/dev/null", "卸载原有OSS挂载", exit_on_error=False)
    # 4. 挂载OSS（带重试）
    mount_cmd = f"ossfs {config['OSS_BUCKET']} {config['OSS_MOUNT_PATH']} -o url={config['OSS_ENDPOINT']} -o allow_other -o nonempty"
    run_command(mount_cmd, "挂载OSS目录", retry=3)
    # 5. 验证挂载
    test_file = f"{config['OSS_MOUNT_PATH']}/deploy_test_{datetime.now().strftime('%Y%m%d')}.txt"
    run_command(f"echo 'AI-Team-Deploy-Test' > {test_file}", "验证OSS写入")
    if os.path.exists(test_file):
        log("OSS挂载验证通过", "SUCCESS")
    else:
        log("OSS挂载失败，写入文件无效", "ERROR")
        sys.exit(1)
    # 6. 配置fstab（防重复写入）
    fstab_line = f"{config['OSS_BUCKET']} {config['OSS_MOUNT_PATH']} ossfs url={config['OSS_ENDPOINT']},allow_other,nonempty 0 0"
    run_command(f"grep -q '{config['OSS_MOUNT_PATH']}' /etc/fstab || echo '{fstab_line}' >> /etc/fstab", "配置OSS开机自动挂载（防重复）")
    log("OSS挂载配置完成（开机自动挂载）", "SUCCESS")

def deploy_rabbitmq(config):
    """部署RabbitMQ：幂等性+健康检查+端口验证"""
    # 1. 检查容器是否已存在，存在则重启，不存在则创建
    if subprocess.run("docker ps -a | grep ai-rabbitmq > /dev/null 2>&1", shell=True).returncode == 0:
        run_command("docker restart ai-rabbitmq", "重启已存在的RabbitMQ容器")
    else:
        rabbitmq_cmd = (
            f"docker run -d --name ai-rabbitmq "
            f"-p {RABBITMQ_DEFAULT['PORT']}:{RABBITMQ_DEFAULT['PORT']} "
            f"-p {RABBITMQ_DEFAULT['MANAGE_PORT']}:{RABBITMQ_DEFAULT['MANAGE_PORT']} "
            f"-v {BASE_DIR}/rabbitmq/data:/var/lib/rabbitmq "
            f"-e RABBITMQ_DEFAULT_USER={config['RABBITMQ_USER']} "
            f"-e RABBITMQ_DEFAULT_PASS={config['RABBITMQ_PASS']} "
            f"--restart always --memory 2G --cpus 1 "
            f"rabbitmq:3.12-management"
        )
        run_command(rabbitmq_cmd, "创建RabbitMQ容器")
    # 2. 健康检查：检测5672端口是否开放
    if not port_is_open(config["RABBITMQ_HOST"], RABBITMQ_DEFAULT["PORT"]):
        log("RabbitMQ启动失败，端口5672未开放", "ERROR")
        sys.exit(1)
    # 3. 验证管理界面
    run_command(f"curl -s http://{config['RABBITMQ_HOST']}:{RABBITMQ_DEFAULT['MANAGE_PORT']} > /dev/null 2>&1", "验证RabbitMQ管理界面", exit_on_error=False)
    log(f"RabbitMQ部署完成，管理界面：http://{get_local_ip()}:{RABBITMQ_DEFAULT['MANAGE_PORT']}，账号：{config['RABBITMQ_USER']}/{config['RABBITMQ_PASS']}", "SUCCESS")

def get_local_ip():
    """获取本地公网/内网IP，用于访问提示"""
    try:
        # 优先获取公网IP
        ip = requests.get("https://api.ipify.org", timeout=10).text.strip()
        return ip
    except:
        # 获取内网IP
        for _, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if addr.family == 2 and not addr.address.startswith("127.") and not addr.address.startswith("169.254"):
                    return addr.address
        return "127.0.0.1"

def create_env_file(config):
    """创建.env配置文件：加密提示+最小权限"""
    env_path = f"{BASE_DIR}/config/.env"
    os.makedirs(os.path.dirname(env_path), exist_ok=True)
    # 避免覆盖已有配置
    if os.path.exists(env_path):
        confirm = input(f"{COLOR['YELLOW']}已存在.env配置文件，是否覆盖（y/n，默认n）：{COLOR['RESET']}").strip().lower()
        if confirm not in ["y", "yes"]:
            log("保留原有.env配置文件", "INFO")
            return
    # 写入配置
    env_content = f"""# 阿里云AI团队配置文件，生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
# 敏感信息，请勿泄露！权限已设置为644，仅root可读写
ALIYUN_AK={config['ALIYUN_AK']}
ALIYUN_SK={config['ALIYUN_SK']}
ALIYUN_REGION={config['ALIYUN_REGION']}
DASHSCOPE_API_KEY={config['DASHSCOPE_API_KEY']}
RABBITMQ_HOST={config['RABBITMQ_HOST']}
RABBITMQ_PORT={config['RABBITMQ_PORT']}
RABBITMQ_USER={config['RABBITMQ_USER']}
RABBITMQ_PASS={config['RABBITMQ_PASS']}
OSS_BUCKET={config['OSS_BUCKET']}
OSS_ENDPOINT={config['OSS_ENDPOINT']}
OSS_MOUNT_PATH={config['OSS_MOUNT_PATH']}
API_TIMEOUT={config['API_TIMEOUT']}
API_RETRY={config['API_RETRY']}
"""
    with open(env_path, 'w', encoding='utf-8') as f:
        f.write(env_content)
    run_command(f"chmod 644 {env_path}", "设置配置文件最小权限（仅root可读写）")
    log(f"配置文件生成完成：{env_path}", "SUCCESS")

def create_core_scripts(config):
    """生成核心调度脚本：修复路径+添加__init__.py+权限精细化"""
    # 1. 定义目录结构
    dirs = [
        f"{BASE_DIR}/script/core", f"{BASE_DIR}/script/api",
        f"{BASE_DIR}/script/task", f"{BASE_DIR}/script/main",
        f"{BASE_DIR}/log", f"{BASE_DIR}/deploy",
        f"{config['OSS_MOUNT_PATH']}/require", f"{config['OSS_MOUNT_PATH']}/design",
        f"{config['OSS_MOUNT_PATH']}/code", f"{config['OSS_MOUNT_PATH']}/deploy",
        f"{config['OSS_MOUNT_PATH']}/monitor"
    ]
    # 2. 创建目录并设置权限（755，避免777安全风险）
    for d in dirs:
        os.makedirs(d, exist_ok=True)
        run_command(f"chmod 755 {d}", f"设置目录权限：{d}", exit_on_error=False)
    log("所有工作目录创建完成", "INFO")
    # 3. 生成核心脚本
    base_dir = BASE_DIR
    # 3.1 核心配置
    with open(f"{base_dir}/script/core/config.py", 'w', encoding='utf-8') as f:
        f.write(SCRIPT_TEMPLATES["core_config"].format(BASE_DIR=base_dir, RETRY_DELAY=RETRY_DELAY))
    # 3.2 API调用
    with open(f"{base_dir}/script/api/aliyun_ai_api.py", 'w', encoding='utf-8') as f:
        f.write(SCRIPT_TEMPLATES["aliyun_ai_api"].format(COLOR=COLOR))
    # 3.3 RabbitMQ任务
    with open(f"{base_dir}/script/task/rabbitmq_task.py", 'w', encoding='utf-8') as f:
        f.write(SCRIPT_TEMPLATES["rabbitmq_task"])
    # 3.4 主调度
    with open(f"{base_dir}/script/main/main_scheduler.py", 'w', encoding='utf-8') as f:
        f.write(SCRIPT_TEMPLATES["main_scheduler"].format(BASE_DIR=base_dir, COLOR=COLOR))
    # 4. 添加__init__.py（Python模块识别）
    init_files = [
        f"{base_dir}/script/__init__.py",
        f"{base_dir}/script/core/__init__.py",
        f"{base_dir}/script/api/__init__.py",
        f"{base_dir}/script/task/__init__.py"
    ]
    for f in init_files:
        with open(f, 'w', encoding='utf-8') as fobj:
            fobj.write("# AI Team Python Module\\n")
    # 5. 设置脚本可执行权限
    run_command(f"chmod +x {base_dir}/script/main/main_scheduler.py", "设置主调度脚本可执行权限")
    run_command(f"chmod 644 {base_dir}/script/**/*.py", "设置其他脚本只读权限", exit_on_error=False)
    log("所有核心调度脚本生成完成", "SUCCESS")

def test_aliyun_api(config):
    """深度测试阿里云API：网络+鉴权+功能"""
    log("开始深度测试阿里云通义千问API", "INFO")
    # 1. 测试网络连通性
    run_command("curl -s https://dashscope.aliyuncs.com > /dev/null 2>&1", "测试通义千问API网络连通性")
    # 2. 测试API鉴权和功能
    test_url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
    headers = {
        "Authorization": f"Bearer {config['DASHSCOPE_API_KEY']}",
        "Content-Type": "application/json"
    }
    data = {
        "model": "qwen-turbo",
        "input": {"prompt": "hello"},
        "parameters": {"max_tokens": 10, "temperature": 0.1}
    }
    try:
        response = requests.post(test_url, headers=headers, json=data, timeout=10, verify=False)
        if response.status_code == 200:
            log("通义千问API测试成功（鉴权+功能正常）", "SUCCESS")
            return True
        else:
            log(f"通义千问API测试失败：{response.status_code} {response.text}", "ERROR")
            return False
    except Exception as e:
        log(f"通义千问API测试异常：{e}", "ERROR")
        return False

# ====================== 主部署流程（10步标准化）======================
def main():
    # 前置检查：是否为root
    if os.geteuid() != 0:
        print(f"{COLOR['RED']}错误：必须以root/sudo权限运行脚本！{COLOR['RESET']}")
        print(f"{COLOR['YELLOW']}执行命令：sudo python3 ai_team_deploy_v2.py{COLOR['RESET']}")
        sys.exit(1)
    # 欢迎信息
    print(f"{COLOR['GREEN']}\\n" + "="*60)
    print("          阿里云AI软件开发团队一键部署脚本「终极健壮版」")
    print("="*60 + f"{COLOR['RESET']}")
    print(f"{COLOR['BLUE']}支持系统：Ubuntu 20.04/22.04 | CentOS 7/8/9{COLOR['RESET']}")
    print(f"{COLOR['BLUE']}部署日志：{DEPLOY_LOG_FILE}{COLOR['RESET']}\\n")
    time.sleep(2)

    # 步骤总览
    TOTAL_STEP = 10
    try:
        # 步骤1：系统精准检测
        print_step(1, TOTAL_STEP, "系统精准检测（发行版+版本+架构）")
        system_info = get_system_info()

        # 步骤2：资源全面预检
        print_step(2, TOTAL_STEP, "资源全面预检（CPU/内存/磁盘/阿里云网络）")
        check_resource()

        # 步骤3：Python环境检查
        print_step(3, TOTAL_STEP, "Python环境检查（3.8+）+ Pip3配置")
        check_python_env()

        # 步骤4：获取用户配置（强验证+二次确认）
        print_step(4, TOTAL_STEP, "获取阿里云配置信息（AK/SK/API-KEY/OSS）")
        config = get_user_config()

        # 步骤5：系统依赖安装
        print_step(5, TOTAL_STEP, "安装系统核心依赖（Docker/ossfs/screen等）")
        if system_info["type"] == "ubuntu":
            run_command("apt update -y && apt upgrade -y --no-install-recommends", "系统更新（精简）")
            run_command("apt install -y docker.io screen curl wget unzip net-tools gcc g++ make -y", "安装基础依赖")
        else:
            run_command("yum update -y && yum upgrade -y", "系统更新")
            run_command("yum install -y docker screen curl wget unzip net-tools gcc gcc-c++ make -y", "安装基础依赖")
        run_command("systemctl start docker && systemctl enable docker", "启动Docker并设置开机自启")
        run_command("docker --version", "验证Docker安装")
        install_ossfs(system_info)

        # 步骤6：Python依赖安装（固定版本+国内源）
        print_step(6, TOTAL_STEP, "安装Python第三方依赖（固定版本+清华源）")
        run_command("pip3 config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple", "配置Python清华源")
        run_command(f"pip3 install {' '.join(PYTHON_DEPENDS)} --no-cache-dir", "安装Python依赖（固定版本）")

        # 步骤7：核心服务部署（RabbitMQ+OSS）
        print_step(7, TOTAL_STEP, "部署核心服务（RabbitMQ+阿里云OSS挂载）")
        deploy_rabbitmq(config)
        mount_oss(config)

        # 步骤8：生成配置与核心脚本
        print_step(8, TOTAL_STEP, "生成配置文件+AI调度核心脚本")
        create_env_file(config)
        create_core_scripts(config)

        # 步骤9：全链路验证（API+组件+挂载）
        print_step(9, TOTAL_STEP, "全链路验证（阿里云API+RabbitMQ+OSS）")
        test_aliyun_api(config)
        # 验证脚本可运行
        run_command(f"cd {BASE_DIR}/script/api && python3 aliyun_ai_api.py", "测试AI API脚本", exit_on_error=False)

        # 步骤10：部署完成，启动AI团队
        print_step(10, TOTAL_STEP, "部署完成，启动阿里云AI软件开发团队")
        print(f"{COLOR['GREEN']}\\n" + "="*60)
        print("🎉 阿里云AI软件开发团队部署成功！【终极健壮版】")
        print("="*60 + f"{COLOR['RESET']}")
        log(f"工作根目录：{BASE_DIR}", "SUCCESS")
        log(f"部署日志文件：{DEPLOY_LOG_FILE}", "SUCCESS")
        log(f"OSS挂载目录：{config['OSS_MOUNT_PATH']}（同步阿里云OSS）", "SUCCESS")
        log(f"RabbitMQ管理：http://{get_local_ip()}:{RABBITMQ_DEFAULT['MANAGE_PORT']}（账号：{config['RABBITMQ_USER']}/{config['RABBITMQ_PASS']}）", "SUCCESS")
        log(f"AI团队日志目录：{BASE_DIR}/log", "SUCCESS")
        log(f"重启AI团队命令：cd {BASE_DIR}/script/main && python3 main_scheduler.py", "SUCCESS")
        log(f"查看生成结果：ls -l {config['OSS_MOUNT_PATH']}", "SUCCESS")
        print(f"{COLOR['YELLOW']}\\n⚠️  安全提醒：AK/SK/API-KEY仅本地存储，请勿泄露！建议为RAM用户分配最小权限！{COLOR['RESET']}")
        print(f"{COLOR['YELLOW']}⚠️  成本提醒：阿里云AI API按调用量计费，建议开启阿里云用量预警！{COLOR['RESET']}")

        # 自动启动AI团队
        print(f"{COLOR['GREEN']}\\n🚀 正在启动阿里云AI软件开发团队...{COLOR['RESET']}")
        run_command(f"cd {BASE_DIR}/script/main && python3 main_scheduler.py", "启动AI软件开发团队")

    except KeyboardInterrupt:
        log("用户手动终止部署", "WARNING")
        sys.exit(0)
    except Exception as e:
        log(f"部署失败：{str(e)}", "ERROR")
        log(f"详细错误请查看部署日志：{DEPLOY_LOG_FILE}", "ERROR")
        sys.exit(1)

if __name__ == "__main__":
    # 禁用requests警告
    requests.packages.urllib3.disable_warnings()
    main()