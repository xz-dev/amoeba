from ./cases/orders.al import 查询订单

日报(当前月份) {
    return 查询订单(月份=当前月份, 超时最多重试=0)
}
