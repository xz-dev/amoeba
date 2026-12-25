from ./config.al import 次数
import ./config.al as 配置

验证() {
	先前 = 次数
	配置.次数 = 1
	return [先前, 次数, 配置.次数]
}
