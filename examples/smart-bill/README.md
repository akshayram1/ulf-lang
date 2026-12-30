# Smart Bill

A small web app with a frontend and a backend. The backend is written in ulf.

```bash
./run.sh
```

Then open http://127.0.0.1:7860. `PORT=8000 ./run.sh` uses another port. Stop it with Ctrl+C.

| File | What it does |
|---|---|
| `bill.ulf` | the calculation, with rules that are proved |
| `server.ulf` | the backend: sends the page, answers `/api/bill` and `/api/proof` |
| `web/` | the frontend: plain HTML, CSS and JavaScript, not ulf |
| `static/build.sh` | builds the version without a server: `bill.ulf` runs in the browser. Fills `static/space/`, for a free Static Space |
| `linux/build.sh` | builds the app for Linux in Docker, and fills `huggingface/` |
| `huggingface/` | everything a Docker Space needs: upload what is inside |

- `run.sh` proves the rules, builds the app and starts it. If a rule is broken, nothing starts.
- Try it: remove `max(..., 0)` in `after_coupon` in `bill.ulf` and run it again. ulf shows an order that breaks the rule.
- The network part uses Python's own `socket`, so the computer needs Python. Only the calculation is proved, not the network and files.
- The server answers one visitor at a time. It is a demo, not a server for many users.
