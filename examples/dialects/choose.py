# 哪个函数会在失败时退出？
def choose(result, fallback):
    # 保留 ? 前的原值
    if result.failed:
        return result
    return fallback
