Pick(demand,stock,reserve) {
	need = Gap(request=demand,available=stock)
	return Limit(amount=need,capacity=reserve)
}

Gap(request,available) {
	if request > available {
		return request - available
	}
	return 0
}

Limit(amount,capacity) {
	if amount > capacity {
		return capacity
	}
	return amount
}

Dispatch(demand,stock,reserve) {
	ceiling = Supply(nearby=stock,distant=reserve)
	if demand > ceiling {
		return reserve
	}
	if demand > stock {
		return demand - stock
	}
	return 0
}

Supply(nearby,distant) {
	return nearby + distant
}

Release(demand,stock,reserve) {
	ceiling = stock + reserve
	return Draw(request=demand,available=stock,ceiling=ceiling)
}

Draw(request,available,ceiling) {
	if request > ceiling {
		return 0
	}
	if request > available {
		return request - available
	}
	return 0
}

class YardLog() {
	pallets = 0
	visits = 0
	Unload(count) {
		this.pallets = this.pallets + count
		return this.pallets
	}
	PlanUnload(count) {
		return this.pallets + count
	}
	CheckIn(drivers) {
		this.visits = this.visits + drivers
		return this.visits
	}
	PlanVisit(drivers) {
		return this.visits + drivers
	}
}

class Bin() {
	free = 0
	held = 0
	Receive(count) {
		this.free = this.free + count
		return this.free + this.held
	}
	Hold(count) {
		if count > this.free {
			return 0
		}
		this.free = this.free - count
		this.held = this.held + count
		return count
	}
}
