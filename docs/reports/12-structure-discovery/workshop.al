原来(x,y,z) {
	return (x + y + y) + z
}

先合(a,b) {
	return a + b
}

倍(u) {
	return u + u
}

拼接(v,w) {
	return 先合(a=w,b=倍(u=v))
}

另一侧(m,n,r) {
	return 拼接(v=n,w=m) + r + 1
}

看似相同(a,b) {
	if a > 7 { return a + b }
	return a + b + b
}

会记一笔(x,y) {
	回执 = 审计.记(量=x)
	return x + y + y
}

转交(v,w) {
	return 拼接(v=v,w=w)
}

打包(x,y) {
	return 合计(左=x,右=y)
}

合计(左,右) {
	return 收尾(数=左 + 右)
}

收尾(数) {
	return 数 + 1
}

class 双表(底) {
	东 = 0
	西 = 0
	刻度 = 底
	进(量) {
		this.东 = this.东 + 量
		return this.东 + this.刻度
	}
	出(量) {
		this.西 = this.西 + 量
		return this.西 + this.刻度
	}
}

class 联表(底) {
	东 = 0
	西 = 0
	进(量) {
		this.东 = this.东 + 量
		return this.东 + 底
	}
	出(量) {
		this.西 = this.西 + 量
		return this.西 + this.东
	}
}

class 外表() {
	东 = 0
	西 = 0
	进(量) {
		this.东 = this.东 + 量
		return this.东
	}
	出(量) {
		回执 = 审计.记(量=量)
		this.西 = this.西 + 量
		return this.西
	}
}
