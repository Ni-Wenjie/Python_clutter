#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 调用测试脚本

功能：通过阿里云 DashScope API 调用 Qwen3 模型进行测试
实现原理：使用 requests 库发送 HTTP POST 请求到 DashScope API，
          并处理返回的 JSON 响应数据
"""

import requests  # 导入 requests 库用于发送 HTTP 请求
import json      # 导入 json 库用于处理 JSON 数据

# API 配置常量
AI_URL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"  # 阿里云 DashScope 正确的 API 端点
AI_API_KEY = "sk-c057ac2dcf6b4dec91b46a0cf76de1cc"  # API 密钥
AI_MODEL = "qwen3-max-2026-01-23"  # 使用的模型名称

# 请求头配置
HEADERS = {
    "Authorization": f"Bearer {AI_API_KEY}",  # 认证头，包含 API 密钥
    "Content-Type": "application/json"  # 内容类型为 JSON
}



# 请求体配置
PAYLOAD = {
    "model": AI_MODEL,  # 指定使用的模型
    "input": {
        "prompt": ""  # 提示词
    },
    "parameters": {
        "max_tokens": 1024,  # 最大生成 token 数
        "temperature": 0.5,  # 生成温度，控制创造性
        "top_p": 0.5,  # 核采样参数
        "presence_penalty": 0.0,  # 存在惩罚
        "frequency_penalty": 0.0  # 频率惩罚
    }
}

def call_ai_api():
    """
    调用 AI API 函数
    
    返回值：
        dict: API 响应的 JSON 数据
    异常：
        requests.RequestException: 请求过程中发生的异常
    """
    try:
        # 发送 POST 请求到 API 端点
        response = requests.post(AI_URL, headers=HEADERS, data=json.dumps(PAYLOAD))
        # 检查响应状态码，若不是 200 则抛出异常
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        # 捕获请求异常并重新抛出
        raise e


def parse_response(response_data):
    """
    解析 API 响应数据
    
    参数：
        response_data (dict): API 响应的 JSON 数据
    返回值：
        str: 解析出的 AI 回复内容
    """
    # 检查响应格式是否正确
    if "output" in response_data and "choices" in response_data["output"]:
        for choice in response_data["output"]["choices"]:
            if "message" in choice and "content" in choice["message"]:
                return choice["message"]["content"]
    return "响应格式错误"

history = [
    {"role": "user", "content": "你好"},
    {"role": "ai", "content": "你好！有什么我可以帮助你的吗？"}
]



if __name__ == "__main__":
    """
    主函数，执行 AI API 调用和响应处理
    """

str = input("请输入：");
PAYLOAD["input"]["prompt"] = str;

while True:         

    #str = input("请输入：");
    #PAYLOAD["input"]["prompt"] = str;

    try:
        # 调用 AI API
        response_data = call_ai_api()
        # 打印完整响应
        #print("完整响应:")
        #print(json.dumps(response_data, ensure_ascii=False, indent=2))
        
        # 解析响应
        ai_reply = parse_response(response_data)
        # 打印 AI 回复
        print("\nAI 回复:")
        print(ai_reply)

        str = input("请输入：");
        PAYLOAD["input"]["prompt"] = str;

    except Exception as e:
        # 捕获并打印所有异常
        print(f"请求失败: {e}")
