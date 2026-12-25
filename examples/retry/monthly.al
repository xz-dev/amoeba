import ./cases/orders.al as order_client

月报(当前月份) {
    return order_client.查询订单(月份=当前月份, 超时最多重试=3)
}
