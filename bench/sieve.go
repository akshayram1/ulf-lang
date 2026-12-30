package main
import "fmt"
func sieve(n int64) int64 {
	flags := make([]bool, n+1)
	for i := range flags { flags[i] = true }
	var count int64
	for i := int64(2); i <= n; i++ {
		if flags[i] { count++; for j := i * i; j <= n; j += i { flags[j] = false } }
	}
	return count
}
func main() { fmt.Println(sieve(30000000)) }
