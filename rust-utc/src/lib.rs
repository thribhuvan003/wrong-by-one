//! Experimental batch fast path for canonical UTC timestamps.
//! Not integrated until parity and end-to-end benefit are measured.
const INVALID: i64 = i64::MIN;
fn digits(bytes: &[u8]) -> Option<i64> {
    bytes.iter().try_fold(0i64, |a, b| if b.is_ascii_digit() { Some(a*10+i64::from(*b-b'0')) } else { None })
}
fn days_before_year(y: i64) -> i64 {
    let n=y-1;
    365*n+n/4-n/100+n/400
}
fn epoch(s: &[u8]) -> Option<i64> {
    if s.len()!=20 || s[4]!=b'-' || s[7]!=b'-' || s[10]!=b'T' || s[13]!=b':' || s[16]!=b':' || s[19]!=b'Z' {return None}
    let (y,m,d,h,mi,se)=(digits(&s[..4])?,digits(&s[5..7])?,digits(&s[8..10])?,digits(&s[11..13])?,digits(&s[14..16])?,digits(&s[17..19])?);
    if !(1..=9999).contains(&y) || !(1..=12).contains(&m) || !(0..=23).contains(&h) || !(0..=59).contains(&mi) || !(0..=59).contains(&se) {return None}
    let leap=y%4==0 && (y%100!=0 || y%400==0);
    let lengths=[31,if leap{29}else{28},31,30,31,30,31,31,30,31,30,31];
    if d<1 || d>lengths[(m-1) as usize] {return None}
    let days=days_before_year(y)-days_before_year(1970)+lengths[..(m-1) as usize].iter().sum::<i64>()+d-1;
    Some(days*86400+h*3600+mi*60+se)
}
/// Python passes a buffer containing count fixed 20-byte ASCII timestamps and a
/// writable count-element i64 buffer. Returns -1 for invalid pointer/size; invalid
/// timestamps use i64::MIN and must fall back to the full Python validator.
/// # Safety
/// Caller must provide valid, disjoint, correctly sized and aligned buffers.
#[no_mangle]
pub unsafe extern "C" fn canonical_utc_batch(input:*const u8, count:usize, output:*mut i64)->i32 {
    if count==0 {return 0}
    if input.is_null() || output.is_null() || count>isize::MAX as usize/20 {return -1}
    let src=unsafe {std::slice::from_raw_parts(input,count*20)};
    let dst=unsafe {std::slice::from_raw_parts_mut(output,count)};
    for (s,o) in src.chunks_exact(20).zip(dst.iter_mut()) {*o=epoch(s).unwrap_or(INVALID)}
    0
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn boundaries() {
        assert_eq!(epoch(b"1970-01-01T00:00:00Z"),Some(0));
        assert_eq!(epoch(b"1969-12-31T23:59:59Z"),Some(-1));
        assert_eq!(epoch(b"2000-02-29T00:00:00Z"),Some(951782400));
        for s in [b"1900-02-29T00:00:00Z",b"2026-04-31T00:00:00Z",b"2026-01-01T24:00:00Z",b"0000-01-01T00:00:00Z",b"2026-01-01T00:00:60Z"] {assert_eq!(epoch(s),None)}
    }
}
