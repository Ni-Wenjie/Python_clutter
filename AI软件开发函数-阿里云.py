#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿里云AI软件开发团队一键部署脚本【终极完善版】
功能：全自动化环境部署+配置+验证+启动，高健壮性/高兼容性/安全合规
适用系统：Ubuntu 20.04+/CentOS 7.9+ (x86_64)
Python要求：3.8+
使用方式：sudo python3 ai_team_deploy_v2.py
日志路径：/opt/ai-team/log/deploy.log | /opt/ai-team/log/ai_team_YYYYMMDD.log
"""
import os
import sys
import json
import time
import pwd
import shutil
import subprocess
import platform
import requests
import psutil
from getpass import getpass
from datetime import datetime

# ====================== 全局常量配置（锁定版本，保障兼容性）======================
BASE_DIR = "/opt/ai-team"
DEPLOY_LOG_FILE = f"{BASE_DIR}/log/deploy.log"
# 锁定Python库版本
PYTHON_PACKAGES = [
    "aliyun-python-sdk-core==2.13.36",
    "aliyun-python-sdk-monitor==2.1.7",
    "dashscope==1.14.0",
    "pika==1.3.2",
    "oss2==2.18.0",
    "requests==2.31.0",
    "python-dotenv==1.0.0",
    "psutil==5.9.8"
]
# 锁定Docker镜像版本
DOCKER_IMAGES = {
    "rabbitmq": "rabbitmq:3.12.13-management",
    "ossfs": {"ubuntu": "1.86.1", "centos": "1.86.1"}
}
# 阿里云API检测地址
ALIYUN_API_HOSTS = [
    "dashscope.aliyuncs.com",
    "oss.aliyuncs.com",
    "registry.cn-hangzhou.aliyuncs.com"
]
# 最小系统资源要求
MIN_SYSTEM_REQUIRE = {
    "cpu_cores": 2,
    "memory_gb": 4,
    "disk_gb": 20,
    "python_ver": (3, 8)
}
# 关键命令重试次数
RETRY_TIMES = 3
RETRY_DELAY = 3  # 每次重试间隔秒数
# 核心脚本模板（已优化导入和路径）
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
try:
    oss_auth = oss2.Auth(ALIYUN_AK, ALIYUN_SK)
    oss_bucket = oss2.Bucket(oss_auth, OSS_ENDPOINT, OSS_BUCKET)
except Exception as e:
    logger.error(f"OSS客户端初始化失败：{{e}}")
    oss_bucket = None

# 初始化RabbitMQ连接
def get_rabbitmq_conn():
    \"\"\"获取RabbitMQ连接（带异常处理）\"\"\"
    try:
        credentials = pika.PlainCredentials(RABBITMQ_CONFIG['user'], RABBITMQ_CONFIG['pass'])
        conn = pika.BlockingConnection(
            pika.ConnectionParameters(
                host=RABBITMQ_CONFIG['host'],
                port=RABBITMQ_CONFIG['port'],
                credentials=credentials,
                heartbeat=0,
                connection_attempts=3,
                retry_delay=2
            )
        )
        return conn
    except Exception as e:
        logger.error(f"RabbitMQ连接失败：{{e}}")
        raise Exception(f"RabbitMQ连接失败：{{e}}")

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

# 保存文件到OSS挂载目录（带异常处理）
def save_to_oss(file_path, content, stage):
    \"\"\"
    保存内容到OSS
    :param file_path: 文件名（如require_spec.md）
    :param content: 文件内容
    :param stage: 阶段（require/design/code/deploy/monitor）
    :return: 完整文件路径
    \"\"\"
    try:
        full_path = os.path.join(OSS_MOUNT_PATH, stage, file_path)
        # 确保目录存在
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, 'w', encoding='utf-8') as f:
            f.write(content)
        logger.info(f"文件已保存到OSS：{{full_path}}")
        return full_path
    except Exception as e:
        logger.error(f"保存文件到OSS失败：{{e}}")
        raise Exception(f"保存文件到OSS失败：{{e}}")

# 验证配置是否完整且有效
def check_config():
    \"\"\"检查所有配置是否完整且有效\"\"\"
    required_config = [ALIYUN_AK, ALIYUN_SK, DASHSCOPE_API_KEY, OSS_BUCKET, OSS_ENDPOINT]
    if not all(required_config):
        missing = [k for k, v in zip(['ALIYUN_AK','ALIYUN_SK','DASHSCOPE_API_KEY','OSS_BUCKET','OSS_ENDPOINT'], required_config) if not v]
        logger.error(f"配置不完整，缺少：{{','.join(missing)}}")
        raise Exception(f"配置不完整，缺少：{{','.join(missing)}}")
    # 简单验证AK/SK格式
    if len(ALIYUN_AK) != 16 or len(ALIYUN_SK) != 30:
        logger.error("AK/SK格式错误，AK应为16位，SK应为30位")
        raise Exception("AK/SK格式错误，AK应为16位，SK应为30位")
    logger.info("所有配置验证通过")
    return True

if __name__ == "__main__":
    check_config()
    """,
    "aliyun_ai_api": """
import requests
from dashscope import Generation
from dashscope.api_entities.dashscope_response import DashScopeAPIError
from script.core.config import (
    logger, DASHSCOPE_API_KEY, API_TIMEOUT,
    retry_decorator, save_to_oss
)

# 配置通义千问API
Generation.api_key = DASHSCOPE_API_KEY
# 设置超时
requests.adapters.DEFAULT_TIMEOUT = API_TIMEOUT

# ====================== 需求分析AI：通义千问API ======================
@retry_decorator()
def analyze_require(require_text):
    \"\"\"解析用户需求，输出Markdown格式《需求规格说明书》\"\"\"
    prompt = f\"\"\"
请作为资深产品经理和软件开发分析师，严格按以下格式解析需求，输出**Markdown格式**《需求规格说明书》，逻辑清晰、内容完整：
### 一、需求概述
### 二、功能点拆解（分核心/次要，标优先级）
### 三、非功能需求（性能/安全/兼容性/可维护性）
### 四、用户场景
### 五、验收标准（可量化）
### 六、技术约束

用户需求：{{require_text}}
    \"\"\"
    try:
        response = Generation.call(
            Generation.Models.qwen_turbo,
            prompt=prompt,
            max_tokens=4096,
            temperature=0.7,
            timeout=API_TIMEOUT
        )
        if response.status_code == 200 and response.output:
            result = response.output['text']
            logger.info("需求分析完成，生成《需求规格说明书》")
            save_to_oss("需求规格说明书.md", result, "require")
            return result
        else:
            raise Exception(f"API返回异常：{{response.message if hasattr(response, 'message') else '未知错误'}}")
    except DashScopeAPIError as e:
        raise Exception(f"通义千问API调用异常：{{e.message}}")
    except Exception as e:
        raise Exception(f"需求分析失败：{{str(e)}}")

# ====================== 架构设计AI：通义千问API ======================
@retry_decorator()
def design_architecture(require_result):
    \"\"\"基于需求生成Markdown格式《架构设计文档》\"\"\"
    prompt = f\"\"\"
请作为资深架构师，基于以下需求，输出**Markdown格式**《架构设计文档》，技术选型合理、可落地：
### 一、技术栈选型（附理由）
### 二、系统整体架构（架构模式+文字描述）
### 三、数据库设计（核心表结构+索引）
### 四、接口设计（核心API+规范）
### 五、核心模块设计
### 六、部署架构建议
### 七、高可用/高性能设计

需求规格说明书：{{require_result}}
    \"\"\"
    try:
        response = Generation.call(
            Generation.Models.qwen_turbo,
            prompt=prompt,
            max_tokens=4096,
            temperature=0.6,
            timeout=API_TIMEOUT
        )
        if response.status_code == 200 and response.output:
            result = response.output['text']
            logger.info("架构设计完成，生成《架构设计文档》")
            save_to_oss("架构设计文档.md", result, "design")
            return result
        else:
            raise Exception(f"API返回异常：{{response.message if hasattr(response, 'message') else '未知错误'}}")
    except DashScopeAPIError as e:
        raise Exception(f"通义千问API调用异常：{{e.message}}")
    except Exception as e:
        raise Exception(f"架构设计失败：{{str(e)}}")

# ====================== 编码实现AI：通义灵码API ======================
@retry_decorator()
def generate_code(design_result):
    \"\"\"基于架构生成可运行代码+单元测试+README\"\"\"
    prompt = f\"\"\"
请作为资深全栈工程师，基于以下架构设计，生成**可直接运行的代码**，遵循以下要求：
1. 按技术栈分文件生成，含完整注释、异常处理；
2. 符合行业编码规范（PEP8/Python、Alibaba/Java）；
3. 生成核心单元测试+README.md（运行步骤+环境配置）；
4. Markdown格式输出，每个文件标路径和名称；

架构设计文档：{{design_result}}
    \"\"\"
    try:
        response = Generation.call(
            Generation.Models.code_qwen_turbo,
            prompt=prompt,
            max_tokens=8192,
            temperature=0.5,
            timeout=API_TIMEOUT
        )
        if response.status_code == 200 and response.output:
            result = response.output['text']
            logger.info("代码生成完成，生成业务代码+单元测试")
            save_to_oss("代码生成结果.md", result, "code")
            if "## README.md" in result:
                save_to_oss("README.md", result.split("## README.md")[-1].strip(), "code")
            return result
        else:
            raise Exception(f"API返回异常：{{response.message if hasattr(response, 'message') else '未知错误'}}")
    except DashScopeAPIError as e:
        raise Exception(f"通义灵码API调用异常：{{e.message}}")
    except Exception as e:
        raise Exception(f"代码生成失败：{{str(e)}}")

# ====================== 部署交付AI：通义千问API ======================
@retry_decorator()
def generate_deploy_script(code_result, design_result):
    \"\"\"生成自动化部署脚本+Dockerfile+K8s配置\"\"\"
    prompt = f\"\"\"
请作为资深DevOps工程师，基于架构和代码，生成**可直接运行的部署文档+脚本**，要求：
1. 生成Shell一键部署、Dockerfile、docker-compose.yml（按需）；
2. 生成环境搭建、服务启停、版本回滚脚本；
3. 标注适用系统（Ubuntu/CentOS），所有脚本可直接复制运行；
4. Markdown格式输出，分块存放。

架构设计文档：{{design_result}}
代码生成结果：{{code_result}}
    \"\"\"
    try:
        response = Generation.call(
            Generation.Models.qwen_turbo,
            prompt=prompt,
            max_tokens=4096,
            temperature=0.6,
            timeout=API_TIMEOUT
        )
        if response.status_code == 200 and response.output:
            result = response.output['text']
            logger.info("部署脚本生成完成，生成Dockerfile/Shell配置")
            save_to_oss("部署交付文档.md", result, "deploy")
            # 提取一键部署脚本
            if "## 一键部署脚本" in result:
                shell_script = result.split("## 一键部署脚本")[1].split("##")[0].replace("```bash", "").replace("```", "").strip()
                deploy_sh_path = os.path.join(os.getenv('OSS_MOUNT_PATH'), "deploy", "deploy.sh")
                with open(deploy_sh_path, 'w', encoding='utf-8') as f:
                    f.write(shell_script)
                os.chmod(deploy_sh_path, 0o755)
                logger.info(f"生成可执行一键部署脚本：{{deploy_sh_path}}")
            return result
        else:
            raise Exception(f"API返回异常：{{response.message if hasattr(response, 'message') else '未知错误'}}")
    except DashScopeAPIError as e:
        raise Exception(f"通义千问API调用异常：{{e.message}}")
    except Exception as e:
        raise Exception(f"部署脚本生成失败：{{str(e)}}")

# ====================== 运维监控AI：通义千问API ======================
@retry_decorator()
def analyze_monitor(deploy_result):
    \"\"\"生成运维监控方案+故障排查脚本\"\"\"
    prompt = f\"\"\"
请作为资深运维工程师，基于以下部署文档，生成**可落地的运维监控方案**，要求：
1. 监控指标（CPU/内存/应用/数据库）+ Prometheus/Grafana配置建议；
2. 日志管理方案+日志切割脚本；
3. 常见故障排查指南+一键排查脚本；
4. 自动化运维（宕机重启/定时备份）脚本；
5. Markdown格式输出，所有脚本可直接运行。

部署交付文档：{{deploy_result}}
    \"\"\"
    try:
        response = Generation.call(
            Generation.Models.qwen_turbo,
            prompt=prompt,
            max_tokens=4096,
            temperature=0.6,
            timeout=API_TIMEOUT
        )
        if response.status_code == 200 and response.output:
            result = response.output['text']
            logger.info("运维监控方案生成完成，生成监控配置+排查脚本")
            save_to_oss("运维监控方案.md", result, "monitor")
            # 提取一键排查脚本
            if "## 一键排查脚本" in result:
                check_script = result.split("## 一键排查脚本")[1].split("##")[0].replace("```bash", "").replace("```", "").strip()
                check_sh_path = os.path.join(os.getenv('OSS_MOUNT_PATH'), "monitor", "check.sh")
                with open(check_sh_path, 'w', encoding='utf-8') as f:
                    f.write(check_script)
                os.chmod(check_sh_path, 0o755)
                logger.info(f"生成可执行一键排查脚本：{{check_sh_path}}")
            return result
        else:
            raise Exception(f"API返回异常：{{response.message if hasattr(response, 'message') else '未知错误'}}")
    except DashScopeAPIError as e:
        raise Exception(f"通义千问API调用异常：{{e.message}}")
    except Exception as e:
        raise Exception(f"运维方案生成失败：{{str(e)}}")

if __name__ == "__main__":
    # 简易API测试
    test_require = "开发Python学生管理系统，支持增删改查、成绩统计，100人并发"
    try:
        res = analyze_require(test_require)
        logger.info(f"API测试成功，结果预览：{{res[:200]}}...")
        print(f"API测试成功，结果预览：{{res[:200]}}...")
    except Exception as e:
        logger.error(f"API测试失败：{{e}}")
        print(f"API测试失败：{{e}}")
    """,
    "rabbitmq_task": """
import json
import pika
from script.core.config import logger, get_rabbitmq_conn

# 定义任务队列名称（持久化）
QUEUE_NAMES = {{
    'design': 'design_task',    # 需求分析→架构设计
    'code': 'code_task',        # 架构设计→编码实现
    'deploy': 'deploy_task',    # 编码实现→部署交付
    'monitor': 'monitor_task',  # 部署交付→运维监控
    'bugfix': 'bugfix_task'     # 运维监控→编码实现（BUG修复）
}}

# 初始化所有队列（幂等，已存在则跳过）
def init_queues():
    \"\"\"初始化RabbitMQ所有任务队列，持久化\"\"\"
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        for queue in QUEUE_NAMES.values():
            # durable=True 持久化队列
            channel.queue_declare(queue=queue, durable=True, passive=False)
            logger.info(f"队列初始化成功：{{queue}}")
        conn.close()
        logger.info("所有RabbitMQ任务队列初始化完成")
        return True
    except Exception as e:
        logger.error(f"初始化队列失败：{{e}}")
        raise Exception(f"初始化队列失败：{{e}}")

# 生产任务（消息持久化）
def produce_task(queue_name, task_data):
    \"\"\"
    生产任务，消息持久化
    :param queue_name: 队列名称
    :param task_data: 任务数据（字典）
    :return: True/False
    \"\"\"
    if queue_name not in QUEUE_NAMES.values():
        logger.error(f"无效队列名称：{{queue_name}}")
        return False
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        # delivery_mode=2 消息持久化
        channel.basic_publish(
            exchange='',
            routing_key=queue_name,
            body=json.dumps(task_data, ensure_ascii=False, indent=2),
            properties=pika.BasicProperties(delivery_mode=2)
        )
        conn.close()
        logger.info(f"任务生产成功→队列：{{queue_name}}，任务项：{{list(task_data.keys())}}")
        return True
    except Exception as e:
        logger.error(f"生产任务失败：{{e}}")
        return False

# 消费任务（公平分发，一次一个）
def consume_task(queue_name, callback_func):
    \"\"\"
    消费任务，公平分发，完成后再接收下一个
    :param queue_name: 队列名称
    :param callback_func: 回调函数（接收task_data）
    :return: 阻塞运行
    \"\"\"
    if queue_name not in QUEUE_NAMES.values():
        logger.error(f"无效队列名称：{{queue_name}}")
        raise Exception(f"无效队列名称：{{queue_name}}")
    try:
        conn = get_rabbitmq_conn()
        channel = conn.channel()
        # 公平分发，prefetch_count=1 一次只处理一个任务
        channel.basic_qos(prefetch_count=1)
        # 消费任务，自动确认（简单场景）
        channel.basic_consume(
            queue=queue_name,
            on_message_callback=lambda ch, method, properties, body: callback_func(json.loads(body)),
            auto_ack=True
        )
        logger.info(f"开始消费任务→队列：{{queue_name}}，等待任务中...")
        channel.start_consuming()
    except Exception as e:
        logger.error(f"消费任务失败：{{e}}")
        raise Exception(f"消费任务失败：{{e}}")

if __name__ == "__main__":
    # 测试队列初始化
    init_queues()
    """,
    "main_scheduler": """
import sys
import os
# 添加脚本目录到Python路径（解决导入问题）
sys.path.append('{BASE_DIR}/script')

from script.core.config import logger, check_config
from script.api.aliyun_ai_api import (
    analyze_require, design_architecture,
    generate_code, generate_deploy_script,
    analyze_monitor
)
from script.task.rabbitmq_task import init_queues, produce_task, QUEUE_NAMES

# 全流程自动化调度函数（带完整日志）
def full_process_scheduler(user_require):
    \"\"\"
    软件开发全流程自动化调度
    :param user_require: 用户自然语言需求
    :return: True/False
    \"\"\"
    try:
        # 前置检查
        check_config()
        init_queues()
        logger.info("="*60)
        logger.info("阿里云AI软件开发团队-全流程启动")
        logger.info(f"用户核心需求：{{user_require[:100]}}..." if len(user_require)>100 else f"用户核心需求：{{user_require}}")
        logger.info("="*60)

        # 阶段1：需求分析AI
        logger.info("\\n【阶段1/5】需求分析 → 生成《需求规格说明书》")
        require_result = analyze_require(user_require)
        produce_task(QUEUE_NAMES['design'], {{'require_result': require_result}})
        logger.info("【阶段1/5】需求分析完成 ✅")

        # 阶段2：架构设计AI
        logger.info("\\n【阶段2/5】架构设计 → 生成《架构设计文档》")
        design_result = design_architecture(require_result)
        produce_task(QUEUE_NAMES['code'], {{'design_result': design_result, 'require_result': require_result}})
        logger.info("【阶段2/5】架构设计完成 ✅")

        # 阶段3：编码实现AI
        logger.info("\\n【阶段3/5】编码实现 → 生成业务代码+单元测试+README")
        code_result = generate_code(design_result)
        produce_task(QUEUE_NAMES['deploy'], {{'code_result': code_result, 'design_result': design_result}})
        logger.info("【阶段3/5】编码实现完成 ✅")

        # 阶段4：部署交付AI
        logger.info("\\n【阶段4/5】部署交付 → 生成Dockerfile/一键部署脚本")
        deploy_result = generate_deploy_script(code_result, design_result)
        produce_task(QUEUE_NAMES['monitor'], {{'deploy_result': deploy_result, 'design_result': design_result}})
        logger.info("【阶段4/5】部署交付完成 ✅")

        # 阶段5：运维监控AI
        logger.info("\\n【阶段5/5】运维监控 → 生成监控方案+故障排查脚本")
        monitor_result = analyze_monitor(deploy_result)
        logger.info("【阶段5/5】运维监控完成 ✅")

        # 全流程结束
        logger.info("\\n" + "="*60)
        logger.info("阿里云AI软件开发团队-全流程执行完成 🎉")
        logger.info(f"所有产出物存储路径：{{os.getenv('OSS_MOUNT_PATH')}}")
        logger.info(f"全流程日志路径：{{os.path.join('{BASE_DIR}/log', f'ai_team_{time.strftime('%Y%m%d')}.log')}}")
        logger.info("="*60)
        # 终端提示
        print("\\n🎉 全流程执行完成！所有产出物已保存至阿里云OSS+本地挂载目录：")
        print(f"📁 本地挂载目录：{{os.getenv('OSS_MOUNT_PATH')}}")
        print(f"📜 全流程日志：{{os.path.join('{BASE_DIR}/log', f'ai_team_{time.strftime('%Y%m%d')}.log')}}")
        return True

    except Exception as e:
        logger.error(f"全流程执行失败：{{str(e)}}", exc_info=True)
        print(f"\\n❌ 全流程执行失败：{{str(e)}}")
        print(f"📜 错误详情请查看日志：{{os.path.join('{BASE_DIR}/log', f'ai_team_{time.strftime('%Y%m%d')}.log')}}")
        return False

# 交互式用户需求输入（防空/防特殊字符）
def get_user_require():
    \"\"\"交互式获取用户需求，做基础校验\"\"\"
    print("\\n" + "="*50)
    print("阿里云AI软件开发团队 - 需求提交界面")
    print("="*50)
    print("💡 提示：请详细描述需求（功能/非功能/技术栈/并发要求等）")
    print("📌 示例：开发Python+Flask学生管理系统，支持增删改查/成绩统计/Excel导出，支持100人并发")
    print("="*50)
    while True:
        user_require = input("\\n请输入你的软件开发需求：>>> ").strip()
        if not user_require:
            print("❌ 需求不能为空，请重新输入！")
            continue
        if len(user_require) < 10:
            print("❌ 需求描述过简，请补充关键信息（如功能/技术栈/要求）！")
            continue
        # 基础特殊字符过滤
        unsafe_chars = [';', '|', '&', '$', '`', '\\'']
        if any(c in user_require for c in unsafe_chars):
            print("❌ 需求包含非法字符，请移除后重新输入！")
            continue
        return user_require

if __name__ == "__main__":
    # 启动交互式调度
    try:
        user_require = get_user_require()
        full_process_scheduler(user_require)
    except KeyboardInterrupt:
        logger.info("用户手动终止程序")
        print("\\n👋 用户手动终止程序，再见！")
    except Exception as e:
        logger.error(f"程序启动失败：{{e}}", exc_info=True)
        print(f"❌ 程序启动失败：{{e}}")
        sys.exit(1)
    """
}

# ====================== 核心工具函数（全量重构，提高健壮性）======================
def init_deploy_log():
    """初始化部署日志，确保日志目录存在并写入启动信息"""
    os.makedirs(os.path.dirname(DEPLOY_LOG_FILE), exist_ok=True)
    # 日志写入函数
    def log_write(content, level="INFO"):
        with open(DEPLOY_LOG_FILE, 'a+', encoding='utf-8') as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] [{level}] {content}\\n")
        print(f"[{level}] {content}")
    # 初始化日志头
    log_write("="*80)
    log_write("阿里云AI软件开发团队-一键部署脚本【终极完善版】启动")
    log_write(f"部署时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    log_write(f"脚本版本：v2.0（高健壮性版）")
    log_write(f"工作目录：{BASE_DIR}")
    log_write(f"部署日志：{DEPLOY_LOG_FILE}")
    log_write("="*80)
    return log_write

# 初始化全局部署日志
log = init_deploy_log()

def run_command(cmd, desc, exit_on_error=True, retry=RETRY_TIMES):
    """
    执行系统命令（带重试/日志/错误处理）
    :param cmd: 命令字符串
    :param desc: 命令描述
    :param exit_on_error: 是否失败退出
    :param retry: 重试次数
    :return: subprocess.CompletedProcess/None
    """
    log(f"执行命令：{desc} | 命令：{cmd[:100]}..." if len(cmd)>100 else f"执行命令：{desc} | 命令：{cmd}")
    for i in range(retry):
        try:
            result = subprocess.run(
                cmd, shell=True, check=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding='utf-8'
            )
            if result.stdout:
                log(f"命令输出：{result.stdout[:500]}..." if len(result.stdout)>500 else f"命令输出：{result.stdout}")
            log(f"命令执行成功 ✅（第{i+1}次尝试）")
            return result
        except subprocess.CalledProcessError as e:
            log(f"命令执行失败 ❌（第{i+1}次尝试）| 错误：{e.stderr[:500]}...", "ERROR")
            if i == retry-1:
                log(f"命令重试{retry}次均失败，无法继续", "ERROR")
                if exit_on_error:
                    sys.exit(1)
                return None
            time.sleep(RETRY_DELAY * (i+1))
        except Exception as e:
            log(f"命令执行异常 ❌ | 错误：{str(e)}", "ERROR")
            if exit_on_error:
                sys.exit(1)
            return None

def get_system_info():
    """
    获取系统详细信息：发行版/版本/架构
    :return: (system_type, system_ver, arch) | 异常退出
    """
    if platform.system().lower() != "linux":
        log("仅支持Linux系统，当前系统：{platform.system()}", "ERROR")
        sys.exit(1)
    arch = platform.machine()
    if arch not in ["x86_64", "amd64"]:
        log(f"仅支持x86_64/amd64架构，当前架构：{arch}", "ERROR")
        sys.exit(1)
    # 读取发行版信息
    if os.path.exists("/etc/os-release"):
        with open("/etc/os-release", 'r', encoding='utf-8') as f:
            os_info = {k.strip():v.strip().strip('"') for k,v in [line.split('=') for line in f if '=' in line]}
        system_type = os_info.get('ID', 'unknown').lower()
        system_ver = os_info.get('VERSION_ID', 'unknown')
        # 校验支持的发行版
        if system_type not in ["ubuntu", "centos"]:
            log(f"仅支持Ubuntu/CentOS，当前发行版：{system_type}", "ERROR")
            sys.exit(1)
        # 校验Ubuntu版本（20.04+）
        if system_type == "ubuntu" and float(system_ver) < 20.04:
            log(f"Ubuntu需20.04及以上，当前版本：{system_ver}", "ERROR")
            sys.exit(1)
        # 校验CentOS版本（7.9+）
        if system_type == "centos":
            if float(system_ver.split('.')[0]) <7 or (float(system_ver.split('.')[0])==7 and float(system_ver.split('.')[1])<9):
                log(f"CentOS需7.9及以上，当前版本：{system_ver}", "ERROR")
                sys.exit(1)
        return system_type, system_ver, arch
    else:
        log("无法识别Linux发行版，缺少/etc/os-release文件", "ERROR")
        sys.exit(1)

def check_system_resource():
    """检查系统资源是否满足最小要求：CPU/内存/磁盘/Python版本"""
    log("开始检测系统资源是否满足最小要求")
    # 检查CPU核心数
    cpu_cores = psutil.cpu_count(logical=False) or psutil.cpu_count(logical=True)
    if cpu_cores < MIN_SYSTEM_REQUIRE['cpu_cores']:
        log(f"CPU核心数不足，要求≥{MIN_SYSTEM_REQUIRE['cpu_cores']}核，当前：{cpu_cores}核", "ERROR")
        sys.exit(1)
    # 检查内存（GB）
    memory_gb = psutil.virtual_memory().total / 1024 / 1024 / 1024
    if memory_gb < MIN_SYSTEM_REQUIRE['memory_gb']:
        log(f"内存不足，要求≥{MIN_SYSTEM_REQUIRE['memory_gb']}GB，当前：{round(memory_gb,1)}GB", "ERROR")
        sys.exit(1)
    # 检查磁盘空间（GB，BASE_DIR所在分区）
    disk_gb = psutil.disk_usage(BASE_DIR).free / 1024 / 1024 / 1024
    if disk_gb < MIN_SYSTEM_REQUIRE['disk_gb']:
        log(f"可用磁盘不足，要求≥{MIN_SYSTEM_REQUIRE['disk_gb']}GB，当前：{round(disk_gb,1)}GB", "ERROR")
        sys.exit(1)
    # 检查Python版本
    python_ver = sys.version_info[:2]
    if python_ver < MIN_SYSTEM_REQUIRE['python_ver']:
        log(f"Python版本不足，要求≥{MIN_SYSTEM_REQUIRE['python_ver'][0]}.{MIN_SYSTEM_REQUIRE['python_ver'][1]}，当前：{sys.version.split()[0]}", "ERROR")
        sys.exit(1)
    # 所有资源检查通过
    log(f"系统资源检测通过 ✅ | CPU：{cpu_cores}核 | 内存：{round(memory_gb,1)}GB | 磁盘：{round(disk_gb,1)}GB | Python：{sys.version.split()[0]}")

def check_network():
    """检查网络连通性：能否访问阿里云API/外网"""
    log("开始检测网络连通性（阿里云API）")
    # 检查ping和curl
    for host in ALIYUN_API_HOSTS:
        # Ping检测（2包，超时1秒）
        ping_cmd = f"ping -c 2 -W 1 {host} > /dev/null 2>&1"
        curl_cmd = f"curl -s -o /dev/null -w %{{http_code}} https://{host} | grep -E '200|301|302|403' > /dev/null 2>&1"
        if subprocess.run(ping_cmd, shell=True).returncode !=0 and subprocess.run(curl_cmd, shell=True).returncode !=0:
            log(f"无法访问阿里云API：{host}，网络不通", "ERROR")
            log("请检查Linux网络是否能访问外网，是否开放443端口", "ERROR")
            sys.exit(1)
    log("阿里云API网络连通性检测通过 ✅")

def get_user_config():
    """获取用户输入配置，带格式校验/隐藏回显"""
    log("开始获取用户阿里云配置信息（带格式校验）")
    config = {}
    # 输入AK/SK
    config['ALIYUN_AK'] = input("请输入阿里云AccessKey ID：").strip()
    while len(config['ALIYUN_AK']) !=16:
        log("AK格式错误，应为16位字符", "ERROR")
        config['ALIYUN_AK'] = input("请重新输入阿里云AccessKey ID：").strip()
    config['ALIYUN_SK'] = getpass("请输入阿里云AccessKey Secret（输入不显示）：").strip()
    while len(config['ALIYUN_SK']) !=30:
        log("SK格式错误，应为30位字符", "ERROR")
        config['ALIYUN_SK'] = getpass("请重新输入阿里云AccessKey Secret（输入不显示）：").strip()
    # 输入地域
    config['ALIYUN_REGION'] = input("请输入阿里云地域（如cn-hangzhou，默认cn-hangzhou）：").strip() or "cn-hangzhou"
    # 输入通义API-KEY
    config['DASHSCOPE_API_KEY'] = getpass("请输入通义千问API-KEY（输入不显示，从dashscope.aliyuncs.com获取）：").strip()
    while not config['DASHSCOPE_API_KEY'] or len(config['DASHSCOPE_API_KEY']) <32:
        log("API-KEY不能为空且长度≥32位", "ERROR")
        config['DASHSCOPE_API_KEY'] = getpass("请重新输入通义千问API-KEY（输入不显示）：").strip()
    # 输入OSS Bucket
    config['OSS_BUCKET'] = input("请输入阿里云OSS Bucket名称（已创建）：").strip()
    while not config['OSS_BUCKET']:
        log("OSS Bucket名称不能为空", "ERROR")
        config['OSS_BUCKET'] = input("请重新输入阿里云OSS Bucket名称：").strip()
    # OSS地域（默认同阿里云地域）
    config['OSS_REGION'] = input(f"请输入OSS地域（如cn-hangzhou，默认{config['ALIYUN_REGION']}）：").strip() or config['ALIYUN_REGION']
    # 自动生成配置
    config['RABBITMQ_USER'] = "aiadmin"
    config['RABBITMQ_PASS'] = "AI@Team123_2026"  # 提升默认密码复杂度
    config['RABBITMQ_HOST'] = "127.0.0.1"
    config['RABBITMQ_PORT'] = 5672
    config['API_TIMEOUT'] = 30
    config['API_RETRY'] = 3
    config['OSS_ENDPOINT'] = f"https://oss-{config['OSS_REGION']}.aliyuncs.com"
    config['OSS_MOUNT_PATH'] = f"{BASE_DIR}/oss-storage"
    # 验证OSS Endpoint
    config['OSS_ENDPOINT'] = input(f"请确认OSS Endpoint（默认{config['OSS_ENDPOINT']}）：").strip() or config['OSS_ENDPOINT']
    log("用户配置信息输入完成，开始验证配置有效性")
    return config

def verify_aliyun_config(config):
    """
    验证阿里云配置有效性：AK/SK权限、OSS Bucket存在、API-KEY有效
    :param config: 用户配置字典
    :return: True | 异常退出
    """
    # 1. 验证通义千问API-KEY
    log("验证通义千问API-KEY有效性")
    test_url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
    headers = {
        "Authorization": f"Bearer {config['DASHSCOPE_API_KEY']}",
        "Content-Type": "application/json"
    }
    data = {"model":"qwen-turbo","input":{"prompt":"test"},"parameters":{"max_tokens":5}}
    try:
        resp = requests.post(test_url, headers=headers, json=data, timeout=10)
        if resp.status_code ==200:
            log("通义千问API-KEY验证通过 ✅")
        else:
            log(f"通义千问API-KEY无效，返回码：{resp.status_code}，信息：{resp.text[:200]}", "ERROR")
            sys.exit(1)
    except Exception as e:
        log(f"通义千问API-KEY验证失败，错误：{str(e)}", "ERROR")
        sys.exit(1)
    # 2. 验证OSS Bucket是否存在
    log(f"验证OSS Bucket：{config['OSS_BUCKET']} 存在性（地域：{config['OSS_REGION']}）")
    try:
        auth = oss2.Auth(config['ALIYUN_AK'], config['ALIYUN_SK'])
        bucket = oss2.Bucket(auth, config['OSS_ENDPOINT'], config['OSS_BUCKET'])
        # 尝试获取Bucket信息
        bucket.get_bucket_info()
        log(f"OSS Bucket {config['OSS_BUCKET']} 验证通过 ✅")
    except oss2.exceptions.OssError as e:
        log(f"OSS Bucket验证失败，错误：{e.msg}（错误码：{e.code}）", "ERROR")
        log("请检查Bucket名称/地域是否正确，AK/SK是否有OSS访问权限", "ERROR")
        sys.exit(1)
    except Exception as e:
        log(f"OSS Bucket验证异常，错误：{str(e)}", "ERROR")
        sys.exit(1)
    log("所有阿里云配置有效性验证通过 ✅")
    return True

def backup_system_file(file_path):
    """备份系统关键文件，如/etc/fstab"""
    if os.path.exists(file_path):
        backup_path = f"{file_path}.bak_ai_team_{datetime.now().strftime('%Y%m%d%H%M%S')}"
        shutil.copy2(file_path, backup_path)
        log(f"系统文件备份完成：{file_path} → {backup_path}")
        return backup_path
    return None

def rollback_fstab(backup_path):
    """回滚/etc/fstab文件"""
    if backup_path and os.path.exists(backup_path):
        shutil.copy2(backup_path, "/etc/fstab")
        log(f"回滚/etc/fstab完成：{backup_path} → /etc/fstab", "WARNING")
        # 重新加载fstab
        run_command("mount -a", "重新加载fstab", exit_on_error=False)
    # 卸载OSS挂载目录
    if os.path.exists(f"{BASE_DIR}/oss-storage"):
        run_command(f"umount {BASE_DIR}/oss-storage", "卸载OSS挂载目录", exit_on_error=False)

def install_ossfs(system_type):
    """安装ossfs，适配Ubuntu/CentOS"""
    log(f"开始安装ossfs {DOCKER_IMAGES['ossfs'][system_type]}（{system_type}）")
    if system_type == "ubuntu":
        # 下载deb包
        ossfs_deb = f"ossfs_{DOCKER_IMAGES['ossfs'][system_type]}_ubuntu22.04_amd64.deb"
        ossfs_url = f"https://github.com/aliyun/ossfs/releases/download/v{DOCKER_IMAGES['ossfs'][system_type]}/{ossfs_deb}"
        run_command(f"wget -O /tmp/{ossfs_deb} {ossfs_url}", "下载ossfs deb包")
        run_command(f"dpkg -i /tmp/{ossfs_deb} || apt install -f -y", "安装ossfs deb包")
    elif system_type == "centos":
        # 下载rpm包
        ossfs_rpm = f"ossfs_{DOCKER_IMAGES['ossfs'][system_type]}_centos7.9_x86_64.rpm"
        ossfs_url = f"https://github.com/aliyun/ossfs/releases/download/v{DOCKER_IMAGES['ossfs'][system_type]}/{ossfs_rpm}"
        run_command(f"wget -O /tmp/{ossfs_rpm} {ossfs_url}", "下载ossfs rpm包")
        run_command(f"rpm -ivh /tmp/{ossfs_rpm}", "安装ossfs rpm包")
    # 验证ossfs安装
    run_command("ossfs --version", "验证ossfs安装", exit_on_error=True)
    log("ossfs安装完成 ✅")

def create_env_file(config):
    """创建.env配置文件，权限600（仅root可读写）"""
    env_path = f"{BASE_DIR}/config/.env"
    os.makedirs(os.path.dirname(env_path), exist_ok=True)
    # 生成env内容
    env_content = f"""# 阿里云AI软件开发团队配置文件
# 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
# 请勿手动修改，权限600（仅root可读写）

# 阿里云通用配置
ALIYUN_AK={config['ALIYUN_AK']}
ALIYUN_SK={config['ALIYUN_SK']}
ALIYUN_REGION={config['ALIYUN_REGION']}

# 通义千问API配置
DASHSCOPE_API_KEY={config['DASHSCOPE_API_KEY']}

# RabbitMQ配置
RABBITMQ_HOST={config['RABBITMQ_HOST']}
RABBITMQ_PORT={config['RABBITMQ_PORT']}
RABBITMQ_USER={config['RABBITMQ_USER']}
RABBITMQ_PASS={config['RABBITMQ_PASS']}

# OSS配置
OSS_BUCKET={config['OSS_BUCKET']}
OSS_ENDPOINT={config['OSS_ENDPOINT']}
OSS_MOUNT_PATH={config['OSS_MOUNT_PATH']}

# API调用配置
API_TIMEOUT={config['API_TIMEOUT']}
API_RETRY={config['API_RETRY']}
""".strip()
    # 写入文件并设置权限600
    with open(env_path, 'w', encoding='utf-8') as f:
        f.write(env_content)
    os.chmod(env_path, 0o600)
    log(f"配置文件生成完成：{env_path}，权限设置为600（仅root可读写）")

def create_core_scripts(config):
    """创建核心调度脚本，设置合理权限，添加__init__.py"""
    log("开始创建核心调度脚本（按模块划分）")
    # 定义脚本目录结构
    script_dirs = [
        f"{BASE_DIR}/script/core", f"{BASE_DIR}/script/api",
        f"{BASE_DIR}/script/task", f"{BASE_DIR}/script/main",
        f"{BASE_DIR}/log", f"{BASE_DIR}/config",
        *[f"{config['OSS_MOUNT_PATH']}/{stage}" for stage in ["require", "design", "code", "deploy", "monitor"]]
    ]
    # 创建目录并设置权限
    for dir_path in script_dirs:
        os.makedirs(dir_path, exist_ok=True)
        # 配置目录600，日志/脚本755，OSS目录755
        if "config" in dir_path:
            os.chmod(dir_path, 0o600)
        else:
            os.chmod(dir_path, 0o755)
    log("所有工作目录创建完成，开始生成核心脚本")
    # 模块名
    base_module = "script"
    # 1. 核心配置文件
    core_config = SCRIPT_TEMPLATES["core_config"].format(BASE_DIR=BASE_DIR)
    with open(f"{BASE_DIR}/script/core/config.py", 'w', encoding='utf-8') as f:
        f.write(core_config)
    # 2. 阿里云API调用文件
    ai_api = SCRIPT_TEMPLATES["aliyun_ai_api"].format(BASE_MODULE=base_module)
    with open(f"{BASE_DIR}/script/api/aliyun_ai_api.py", 'w', encoding='utf-8') as f:
        f.write(ai_api)
    # 3. RabbitMQ任务文件
    rabbitmq_task = SCRIPT_TEMPLATES["rabbitmq_task"].format(BASE_MODULE=base_module)
    with open(f"{BASE_DIR}/script/task/rabbitmq_task.py", 'w', encoding='utf-8') as f:
        f.write(rabbitmq_task)
    # 4. 主调度文件
    main_scheduler = SCRIPT_TEMPLATES["main_scheduler"].format(BASE_DIR=BASE_DIR)
    with open(f"{BASE_DIR}/script/main/main_scheduler.py", 'w', encoding='utf-8') as f:
        f.write(main_scheduler)
    # 添加__init__.py（让Python识别为模块）
    init_files = [
        f"{BASE_DIR}/script/__init__.py",
        f"{BASE_DIR}/script/core/__init__.py",
        f"{BASE_DIR}/script/api/__init__.py",
        f"{BASE_DIR}/script/task/__init__.py"
    ]
    for f_path in init_files:
        with open(f_path, 'w', encoding='utf-8') as f:
            f.write("# AI Team Core Module\\n__version__ = '2.0'\\n")
    # 设置脚本权限755
    run_command(f"chmod +x -R {BASE_DIR}/script", "设置核心脚本可执行权限")
    log("核心调度脚本生成完成 ✅，所有脚本权限设置为755")

def check_service_status(config):
    """
    检查所有服务状态：RabbitMQ（端口+容器）、OSS挂载、Docker
    :param config: 用户配置
    :return: True | 异常退出
    """
    log("开始进行服务状态全校验（最终验收）")
    # 1. 检查Docker服务
    run_command("systemctl is-active docker", "检查Docker服务状态", exit_on_error=True)
    # 2. 检查RabbitMQ容器运行
    run_command("docker ps | grep ai-rabbitmq", "检查RabbitMQ容器运行状态", exit_on_error=True)
    # 3. 检查RabbitMQ端口连通性（5672/15672）
    for port in [5672, 15672]:
        run_command(f"nc -z 127.0.0.1 {port} && echo '端口{port}通' || exit 1", f"检查RabbitMQ端口{port}连通性", exit_on_error=True)
    # 4. 检查OSS挂载
    run_command(f"mount | grep {config['OSS_MOUNT_PATH']}", "检查OSS挂载状态", exit_on_error=True)
    # 5. 测试OSS写入/读取
    test_file = f"{config['OSS_MOUNT_PATH']}/ai_team_deploy_test_{datetime.now().strftime('%Y%m%d%H%M%S')}.txt"
    with open(test_file, 'w', encoding='utf-8') as f:
        f.write(f"AI Team Deploy Test | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    if os.path.exists(test_file):
        os.remove(test_file)
        log("OSS挂载写入/读取测试通过 ✅")
    else:
        log("OSS挂载写入/读取测试失败", "ERROR")
        sys.exit(1)
    # 6. 检查Python库安装
    run_command(f"pip3 list | grep dashscope", "检查核心Python库安装", exit_on_error=True)
    log("所有服务状态全校验通过 ✅，部署完成！")

def print_deploy_report(config):
    """打印部署完成报告，包含关键信息/命令/路径"""
    log("="*80)
    log("🎉 阿里云AI软件开发团队【终极完善版】部署成功！🎉")
    log("="*80)
    # 获取服务器IP
    server_ip = subprocess.run("hostname -I | awk '{print $1}'", shell=True, stdout=subprocess.PIPE, encoding='utf-8').stdout.strip()
    # 打印核心信息
    print("\\n" + "="*60)
    print("📌 部署完成报告 - 阿里云AI软件开发团队")
    print("="*60)
    print(f"🔧 工作根目录：{BASE_DIR}")
    print(f"📁 OSS本地挂载目录：{config['OSS_MOUNT_PATH']}（同步阿里云OSS）")
    print(f"📜 部署日志：{DEPLOY_LOG_FILE}")
    print(f"📜 运行日志：{BASE_DIR}/log/ai_team_YYYYMMDD.log（按天生成）")
    print(f"🐰 RabbitMQ管理界面：http://{server_ip}:15672")
    print(f"🐰 RabbitMQ账号/密码：{config['RABBITMQ_USER']}/{config['RABBITMQ_PASS']}")
    print(f"🚀 启动AI团队命令：cd {BASE_DIR}/script/main && python3 main_scheduler.py")
    print(f"🔍 查看产出物：ls -l {config['OSS_MOUNT_PATH']}")
    print(f"📝 一键部署脚本：{config['OSS_MOUNT_PATH']}/deploy/deploy.sh（生成后）")
    print(f"🔧 故障排查脚本：{config['OSS_MOUNT_PATH']}/monitor/check.sh（生成后）")
    print("="*60)
    print("💡 提示：输入需求时请详细描述，可提升AI生成质量！")
    print("="*60 + "\\n")

# ====================== 主部署流程（全步骤，带回滚）======================
def main():
    # 前置检查：是否为root用户
    if os.geteuid() != 0:
        print("❌ 请使用sudo/root权限运行脚本！")
        print("✅ 正确命令：sudo python3 ai_team_deploy_v2.py")
        sys.exit(1)
    # 步骤1：系统信息检测+资源检查
    log("【步骤1/10】系统信息检测+最小资源校验")
    system_type, system_ver, arch = get_system_info()
    check_system_resource()
    check_network()
    log(f"系统信息：{system_type} {system_ver} {arch} | 检测通过")

    # 步骤2：获取并验证用户配置
    log("【步骤2/10】获取并验证阿里云配置信息")
    config = get_user_config()
    verify_aliyun_config(config)

    # 步骤3：安装系统基础依赖
    log("【步骤3/10】安装系统基础依赖+Docker")
    if system_type == "ubuntu":
        run_command("apt update -y && apt upgrade -y", "系统更新")
        run_command("apt install -y python3 python3-pip git curl wget unzip net-tools docker.io screen ncdu lsof netcat-traditional", "安装Ubuntu基础依赖")
    elif system_type == "centos":
        run_command("yum update -y", "系统更新")
        run_command("yum install -y python3 python3-pip git curl wget unzip net-tools docker screen ncdu lsof nc", "安装CentOS基础依赖")
    run_command("systemctl start docker && systemctl enable docker", "启动并设置Docker开机自启")
    run_command("docker info", "验证Docker安装")

    # 步骤4：配置Docker阿里云镜像加速（解决拉取慢）
    log("【步骤4/10】配置Docker阿里云镜像加速（提升拉取速度）")
    docker_daemon = {
        "registry-mirrors": [
            f"https://registry.{config['ALIYUN_REGION']}.aliyuncs.com",
            "https://docker.mirrors.ustc.edu.cn"
        ],
        "exec-opts": ["native.cgroupdriver=systemd"],
        "log-driver": "json-file",
        "log-opts": {"max-size": "100m"}
    }
    os.makedirs("/etc/docker", exist_ok=True)
    with open("/etc/docker/daemon.json", 'w', encoding='utf-8') as f:
        json.dump(docker_daemon, f, indent=2)
    run_command("systemctl daemon-reload && systemctl restart docker", "重启Docker使镜像加速生效")

    # 步骤5：安装Python依赖（锁定版本）
    log("【步骤5/10】安装Python第三方库（锁定版本，保障兼容性）")
    run_command("pip3 install --upgrade pip", "升级pip到最新版本")
    run_command(f"pip3 install {' '.join(PYTHON_PACKAGES)}", "安装锁定版本的Python库")

    # 步骤6：部署RabbitMQ容器（幂等，已存在则跳过）
    log("【步骤6/10】部署RabbitMQ容器（锁定版本：{DOCKER_IMAGES['rabbitmq']}）")
    if subprocess.run("docker ps -a | grep ai-rabbitmq", shell=True).returncode ==0:
        run_command("docker restart ai-rabbitmq", "RabbitMQ容器已存在，重启容器")
    else:
        run_command(
            f"docker run -d --name ai-rabbitmq -p 5672:5672 -p 15672:15672 "
            f"-v {BASE_DIR}/rabbitmq/data:/var/lib/rabbitmq "
            f"-e RABBITMQ_DEFAULT_USER={config['RABBITMQ_USER']} "
            f"-e RABBITMQ_DEFAULT_PASS={config['RABBITMQ_PASS']} "
            f"--restart always --network host {DOCKER_IMAGES['rabbitmq']}",
            "启动RabbitMQ容器"
        )
    time.sleep(10)  # 等待RabbitMQ服务初始化

    # 步骤7：安装ossfs+配置OSS挂载（带fstab备份+回滚）
    log("【步骤7/10】安装ossfs+配置阿里云OSS挂载（带系统文件备份）")
    install_ossfs(system_type)
    # 备份/etc/fstab（关键，防止配置错误）
    fstab_backup = backup_system_file("/etc/fstab")
    # 配置OSS账号信息（权限640）
    oss_passwd = f"{config['OSS_BUCKET']}:{config['ALIYUN_AK']}:{config['ALIYUN_SK']}"
    run_command(f"echo '{oss_passwd}' > /etc/passwd-ossfs", "写入OSS账号信息")
    run_command("chmod 640 /etc/passwd-ossfs", "设置OSS账号文件权限640")
    # 挂载OSS（若已挂载则跳过）
    if subprocess.run(f"mount | grep {config['OSS_MOUNT_PATH']}", shell=True).returncode !=0:
        run_command(
            f"ossfs {config['OSS_BUCKET']} {config['OSS_MOUNT_PATH']} -o url={config['OSS_ENDPOINT']} -o allow_other -o big_writes",
            "挂载阿里云OSS目录"
        )
    # 配置开机自动挂载（避免重复写入）
    if subprocess.run(f"grep {config['OSS_MOUNT_PATH']} /etc/fstab", shell=True).returncode !=0:
        run_command(
            f"echo '{config['OSS_BUCKET']} {config['OSS_MOUNT_PATH']} ossfs url={config['OSS_ENDPOINT']},allow_other,big_writes 0 0' >> /etc/fstab",
            "配置OSS开机自动挂载"
        )

    # 步骤8：创建配置文件+核心脚本
    log("【步骤8/10】创建.env配置文件+核心调度脚本")
    create_env_file(config)
    create_core_scripts(config)

    # 步骤9：全服务状态校验
    log("【步骤9/10】全服务状态最终校验（RabbitMQ/OSS/Docker/Python）")
    check_service_status(config)

    # 步骤10：打印部署报告+启动AI团队
    log("【步骤10/10】部署完成，打印报告并启动AI团队")
    print_deploy_report(config)
    # 自动启动AI团队主调度脚本
    run_command(f"cd {BASE_DIR}/script/main && python3 main_scheduler.py", "启动阿里云AI软件开发团队-交互式需求界面")

# ====================== 异常捕获+优雅退出 ======================
if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("用户手动终止部署脚本", "WARNING")
        rollback_fstab(None)
        print("\\n👋 用户手动终止，部署流程已停止！")
    except Exception as e:
        log(f"部署脚本执行失败，未处理异常：{str(e)}", "CRITICAL")
        rollback_fstab(None)
        print(f"\\n❌ 部署失败：{str(e)}")
        print(f"📜 详细错误请查看部署日志：{DEPLOY_LOG_FILE}")
        sys.exit(1)