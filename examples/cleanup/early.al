effect 读取()
effect 关闭()

处理() {
	结果 = 读取()
	出口 = 0
	if 结果.超时 { return 1 }
	收尾 = 关闭()
	if 收尾.超时 { return 2 }
	return 出口
}
