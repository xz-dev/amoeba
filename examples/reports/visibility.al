from ./private_counter.al import 计数器

交还() {
	甲 = 计数器()
	增加 = 甲.取操作()
	乙 = 甲
	return [增加(), 乙.读数(), 增加(), 甲.读数()]
}

越界() {
	甲 = 计数器()
	乙 = 甲
	return 乙.次数
}
