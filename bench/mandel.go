package main
import "fmt"
func mandel(size, limit int64) int64 {
	var total int64
	for py := int64(0); py < size; py++ {
		for px := int64(0); px < size; px++ {
			cx := float64(px)*3.0/float64(size) - 2.0
			cy := float64(py)*3.0/float64(size) - 1.5
			x, y, n := 0.0, 0.0, int64(0)
			for n < limit && float64(x*x)+float64(y*y) <= 4.0 {
				t := float64(float64(x*x)-float64(y*y)) + cx
				y = float64(2.0*x*y) + cy
				x = t
				n++
			}
			total += n
		}
	}
	return total
}
func main() { fmt.Println(mandel(900, 200)) }
