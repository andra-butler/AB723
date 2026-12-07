# AB723

A small, persistent command-line key-value database implemented in Python.

## Run

```sh
python3 main.py
```

The database creates `data.db` in the current working directory. Send commands
on standard input, one per line; enter `EXIT` or send EOF to close the program.
Values containing spaces can be quoted:

```text
SET greeting "hello world"
GET greeting
```

Supported commands are `SET`, `GET`, `DEL`, `EXISTS`, `MSET`, `MGET`,
`EXPIRE`, `TTL`, `RANGE`, `BEGIN`, `COMMIT`, `ABORT`, `HSET`, `HGET`,
`HGETALL`, `LPUSH`, `RPUSH`, `LRANGE`, `INCR`, `DECR`, and `FLUSHDB`.
`LPOP` is also supported for compatibility with the course Gradebot.

`RANGE` bounds are inclusive; an empty bound means unbounded. Its output is
the matching keys in lexicographical order followed by `END`.

## Test and lint

```sh
python3 -m unittest discover -s tests -v
ruff check .
```

GitHub Actions runs the unit tests and Ruff lint checks on pushes and pull
requests.
