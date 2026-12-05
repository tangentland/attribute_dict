# attribute_dict

A `dict` subclass you can read and write with dot notation, nested key paths, and JSON
round-tripping, with optional persistence to a JSON file or S3. `AD` has been battle
tested in production for over 10 years.

```python
from attribute_dict import AD

cfg = AD({"db": {"host": "localhost", "port": 5432}})
cfg.db.host            # 'localhost'
cfg["db.port"]         # 5432
cfg["cache.ttl"] = 60  # creates the 'cache' node
cfg.deep_keys()        # ['cache', 'cache.ttl', 'db', 'db.host', 'db.port']
```

Single module, no runtime dependencies, Python 3.10+.

## Install

```bash
pip install git+https://bitbucket.org/at0l/attribute_dict.git
# or, from a checkout
pip install .
```

## Classes

| Name | What it is |
|------|------------|
| `AD` | Attribute dict: dot access, nested keys, JSON, file persistence. |
| `CAD` | Consul attribute dict. An `AD` that also accepts `/` as a separator, loads Consul KV records, fires callbacks on set, and can persist to S3. |
| `ConsulAD` | Alias for `CAD`. |

## AD

### Access

Nested dicts become `AD` on assignment, so attribute chains work all the way down.

```python
d = AD({"a": {"b": {"c": 1}}})
d.a.b.c           # 1
d["a.b.c"]        # 1
"a.b" in d        # True
d["x.y.z"] = 2    # intermediate nodes are created
del d["a.b.c"]    # nested delete
d.missing         # AttributeError
d["missing"]      # KeyError
```

Attribute access, item access and dotted paths can be mixed freely in one chain, for both
reads and writes, because every node is an `AD`:

```python
d = AD({"a": {"b": {"c": 1}}})
d.a["b"].c        # 1
d["a"].b["c"]     # 1
d.a["b.c"]        # 1
d["a.b"].c        # 1
d.a["b"].c = 2    # sets a.b.c
d["a"].x = 3      # sets a.x
```

`CAD` accepts `/` as well: `c.svc["db/host"]`, `c["svc/db"].host`.

Keys are coerced to `str`; `bytes` keys are decoded.

### Building and merging

`AD(...)` and `update(...)` accept any mix of:

- dicts and other mappings, including `AD`
- a list of `(key, value)` pairs, or a single pair
- JSON as `bytes`
- a path to an existing JSON file (as `str`)
- keyword arguments

```python
d = AD({"a": 1}, b=2)
d.update([("c", 3)])
d.update(b'{"e": 5}')
d.update("/etc/myapp/config.json")
merged = d + AD(f=6)   # new AD; d is unchanged
```

Nested values are merged key by key, not replaced. Lists of dicts become lists of `AD`.

### Querying

```python
d = AD({"config": {"db": {"host": "h", "port": 1}, "cache": {"ttl": 60}}})
d.deep_keys()                 # every dotted path, sorted
d.deep_items()                # (dotted_path, value) pairs, sorted
d.retrieve("config.db.*")     # glob match on dotted paths, returns an AD
d.retrieve(r"config\.c.*", method="re")   # regex match
```

### JSON

```python
s = d.jstr()           # pretty JSON, sorted keys; also to_json() and dumps()
d.dump("out/d.json")   # writes the file, creating the directory
AD.loads(s)            # str or bytes -> AD (a JSON list -> list of AD)
AD.load("out/d.json")
d.as_dict()            # plain dict
```

Values JSON can't encode are rendered with `str()`, so a `datetime` becomes
`"2024-01-01 00:00:00"`.

### File persistence

```python
d = AD(persistTGT="/var/lib/myapp/state.json")   # loads the file if it exists
d.count = 1
d.sync()                                          # writes it back
AD(persistTGT="/var/lib/myapp/state.json", flush=True)   # start from {}
```

A `persistTGT` that does not start with `/` or `.` is resolved against the directory of
`attribute_dict.py`, not the current directory. Use an absolute path.

## CAD

`CAD` adds the following to `AD`.

### Slash-separated keys

`/` works as a separator, and leading, trailing and doubled separators are dropped.
Nested nodes are `CAD` too.

```python
from attribute_dict import CAD

c = CAD()
c["service/db/host"] = "localhost"
c.service.db.host        # 'localhost'
c["/service/db/"]        # the db node
"service/db/host" in c   # True
c.get("service/db/host") # 'localhost'
c.put("service/db/port", 5432)
c.delete("service/db/port")
```

### Consul KV records

A record from the Consul KV API is stored under its key, with its `Value` JSON-decoded when
possible.

```python
c.update({
    "Key": "service/config", "Value": '{"host": "localhost"}',
    "CreateIndex": 1, "ModifyIndex": 2, "LockIndex": 0, "Flags": 0, "Session": "",
})
c.service.config.host    # 'localhost'
```

### Callbacks

```python
def on_change(key, value):
    print(key, value)

c = CAD()
c.register_callback(on_change, "db/host")
c["db/host"] = "a"                       # prints: db.host a
c.update({"db": {"host": "b"}})          # prints: db.host b
c.remove_callback("db/host", on_change)

CAD({"a": 1}, callback=(on_change, "x"))       # one callback for one key
CAD({"a": 1}, callbacks=[(on_change, "x")])    # several
CAD({"a": 1}, callback=on_change)              # every key
```

A callback is called with the dotted key and the new value whenever that exact path is set
on the `CAD` it was registered on: by item or attribute assignment, `put()` or `update()`.
`update()` with a nested dict sets, and reports, each leaf. Setting a value on a child node
(`c.db.host = "x"`) does not notify callbacks on the parent. Callbacks passed to the
constructor are registered after the initial data loads, so they don't fire for it.
Registering the same callback twice for a key has no effect.

### Persistence

File persistence works as in `AD`. `sync()` writes to whichever mode was set last.

S3 persistence needs a manager object set once, shared by every `CAD`:

```python
CAD.s3_mgr = my_s3_mgr
c = CAD(s3_params={"bucket": "my-bucket", "key": "app/state.json", "metadata": {}})
c.sync()     # calls my_s3_mgr.put(bucket, key, json_text, metadata=...)
```

The manager must provide `exists(bucket, key)`, `get(bucket, key)`,
`get_metadata(bucket, key)` and `put(bucket, key, body, metadata=...)`. `metadata` is stored
as S3 object metadata and gets `tnumber` and `tstamp` timestamps if not given.

## Helpers

| Name | Does |
|------|------|
| `to_AD(obj)`, `to_CAD(obj)`, `to_DICT(obj)` | Recursively convert nested dicts and lists. |
| `json_safe(obj)` | Pretty, sorted JSON for any object. |
| `JSONEncoder` | Encoder used by `jstr()`. |
| `get_hash(obj)` | MD5 hex digest of a key-order-independent repr. Equal dicts give equal hashes. |
| `get_hash_int(obj)` | Same, as an `int`. |
| `escape_chars(text, chars)` | Backslash-escape each of `chars` in `text`. |
| `Attribute_Dict_Exception`, `Attribute_Dict_Error` | Exceptions with `message`, `payload` and `to_dict()`. |

## Behavior that differs from dict

- `get(key, default)` with a truthy default **stores** the default, like `setdefault`. A falsy
  default (`0`, `""`, `None`) is ignored and `None` is returned for a missing key.
- `pop(key)` returns a `(key, value)` tuple and takes no default.
- Deleting a missing key, by item or attribute, does nothing.
- `hash(d)` is `id(d)`, so an `AD` can go in a set, but two equal `AD`s hash differently.
- `copy()` is a deep copy.
- `items()`, `keys()` and `values()` return lists.

## Gotchas

### Filenames and IP addresses as keys

Every `.` in a key is a path separator, and in `CAD` so is every `/`. There is no escape. A
filename or IP address used as a key is stored as nested nodes, not as one key:

```python
d = AD({"10.0.0.1": "web", "config.json": "/etc/app"})
d["10.0.0.1"]     # 'web', so lookups look fine
d.keys()          # ['10', 'config']
d.jstr()          # {"10": {"0": {"0": {"1": "web"}}}, "config": {"json": "/etc/app"}}
```

This happens however the key gets in: the constructor, `update()`, assignment, `load()` and
`loads()`, and plain dicts assigned as values. A lookup with the same key still works, but:

- `keys()`, `len()`, iteration, `deep_keys()` and JSON output show the split path, not the
  key you set. A JSON file with such keys does not round-trip.
- Keys that share a prefix overwrite each other with no error. Setting `"app.log"` and then
  `"app"` drops `app.log`. Setting `"10.0.0"` and then `"10.0.0.1"` replaces the value at
  `10.0.0` with a node.
- `CAD` also splits on `/` and drops empty segments, so `"/var/log/app.log"` is stored as
  `var.log.app.log`.

Encode such keys before you use them, for example `ip.replace(".", "_")`, or keep them as
values in a list of records: `[{"ip": "10.0.0.1", "role": "web"}]`.

## Performance

Nanoseconds per access with 10,000 keys spread evenly over nesting levels 0 to 8, best of
7, Python 3.14 on an Apple M3 Max. The 1.0.2 columns are the release before the access fast
path. For scale, `d['a']['b']` on a plain nested `dict` takes 100 ns on the same data.

| Operation | AD | AD 1.0.2 | CAD | CAD 1.0.2 |
|---|---:|---:|---:|---:|
| get `d['a']['b']` | 122 | 497 | 127 | 1740 |
| get `d['a.b']` | 355 | 825 | 834 | 2896 |
| get `d.a.b` | 323 | 759 | 336 | 2044 |
| get `o.a.b`, where `o.__dict__` is an `AD` or `CAD` | 291 | 635 | 303 | 1650 |
| set `d['a']['b'] = v` | 378 | 705 | 1457 | 2785 |
| set `d['a.b'] = v` | 1083 | 3190 | 8201 | 8070 |
| set `d.a.b = v` | 513 | 889 | 1594 | 2948 |
| build from a plain dict (ms) | 10 | 11 | 199 | 303 |

Chained item access, `d['a']['b']`, is the fastest read: each step is a plain dict lookup.
A dotted key is parsed on every read, and attribute access adds one Python call per level.
`CAD` sets cost more than `AD` sets because each one normalizes the key and checks for
callbacks.

## Known issues

- `CAD` S3 loading never loads: `s3_load()` reads the wrong config keys and returns, rather
  than raises, an `Attribute_Dict_Exception`. Writing with `sync()` works.

## Tests

```bash
pip install pytest
pytest
```
