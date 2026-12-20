#![forbid(unsafe_code)]

use std::num::NonZeroU32;

// FreeBSD amd64, LP64. Snapshot acquisition and synchronization remain with the caller.
pub fn available_bytes(free: u32, free_target: u32, inactive: u32, inactive_target: u32) -> u64 {
    let free_pages = free.saturating_sub(free_target);
    let inactive_pages = inactive.saturating_sub(inactive_target);
    (u64::from(free_pages) + u64::from(inactive_pages)) * 4096
}

// Only the priq selector. Keep absence distinct from a real RX queue numbered zero.
pub fn tx_queue(flow: Option<u16>, queues: NonZeroU32) -> u32 {
    u32::from(flow.unwrap_or(0)) % queues
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independent_reserves_and_wide_sum() {
        assert_eq!(available_bytes(0, 1, 1, 0), 4096);
        assert_eq!(available_bytes(1, 0, 0, 1), 4096);
        assert_eq!(available_bytes(u32::MAX, 0, 1, 0), 1_u64 << 44);
    }

    #[test]
    fn missing_tag_and_changed_width() {
        let two = NonZeroU32::new(2).unwrap();
        assert_eq!(tx_queue(None, two), 0);
        assert_eq!(tx_queue(Some(2), two), 0);
        assert_eq!(tx_queue(Some(2), NonZeroU32::new(4).unwrap()), 2);
        assert!(NonZeroU32::new(0).is_none());
    }
}
