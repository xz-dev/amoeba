use std::io::{self, BufRead};

fn fourth(free: u32, target: u32, inactive: u32, reserve: u32) -> u64 {
    let credit = inactive.saturating_sub(reserve);
    (u64::from(free) + u64::from(credit)).saturating_sub(u64::from(target))
}

fn fifth(free: u32, target: u32, inactive: u32, reserve: u32) -> u64 {
    let free = free.saturating_sub(target);
    let inactive = inactive.saturating_sub(reserve);
    u64::from(free) + u64::from(inactive)
}

fn main() {
    for line in io::stdin().lock().lines() {
        let row = line.unwrap();
        let mut fields = row.split_whitespace().map(|x| x.parse::<u32>().unwrap());
        let [f, t, i, j] = std::array::from_fn(|_| fields.next().unwrap());
        assert!(fields.next().is_none());
        println!("{} {}", fourth(f, t, i, j), fifth(f, t, i, j));
    }
}
