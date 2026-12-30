fn mandel(size: i64, limit: i64) -> i64 {
    let mut total = 0i64;
    for py in 0..size {
        for px in 0..size {
            let cx = px as f64 * 3.0 / size as f64 - 2.0;
            let cy = py as f64 * 3.0 / size as f64 - 1.5;
            let (mut x, mut y, mut n) = (0.0f64, 0.0f64, 0i64);
            while n < limit && x * x + y * y <= 4.0 {
                let t = x * x - y * y + cx;
                y = 2.0 * x * y + cy;
                x = t;
                n += 1;
            }
            total += n;
        }
    }
    total
}
fn main() { println!("{}", mandel(900, 200)); }
