import concurrent.futures
import time

def task(name, delay):
    print(f"线程 {name} 开始执行")
    time.sleep(delay)
    print(f"线程 {name} 执行结束")
    return f"{name} 完成，耗时 {delay} 秒"

if __name__ == "__main__":
    start_time = time.time()
    
    # 创建线程池，最大线程数为2
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
        # 提交任务到线程池
        future1 = executor.submit(task, "A", 20)
        future2 = executor.submit(task, "B", 2)
        future3 = executor.submit(task, "C", 5)
        future4 = executor.submit(task, "D", 10)
        future5 = executor.submit(task, "E", 3)
        future6 = executor.submit(task, "F", 15)

        # 获取任务返回结果（阻塞直到任务完成）
        print(future1.result())
        print(future2.result())
        print(future3.result())
        print(future4.result())
        print(future5.result())
        print(future6.result())
    
    print(f"总耗时: {time.time() - start_time:.2f} 秒")