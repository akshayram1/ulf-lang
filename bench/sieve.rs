fn sieve(n: i64) -> i64 {
    let mut flags = vec![true; (n + 1) as usize];
    let mut count = 0i64;
    for i in 2..=n {
        if flags[i as usize] {
            count += 1;
            let mut j = i * i;
            while j <= n {
                flags[j as usize] = false;
                j += i;
            }
        }
    }
    count
}
fn main() { println!("{}", sieve(30000000)); }
