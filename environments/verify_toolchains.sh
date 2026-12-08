#!/usr/bin/env bash
set -euo pipefail
mode=$1
image=$2
project=$(cd "$(dirname "$0")/.." && pwd)
case "$mode" in
  coreutils)
    d=$(mktemp -d "$project/runs/.ffi-coreutils.XXXXXX"); trap 'rm -rf "$d"' EXIT
    printf 'int add(int a,int b){return a+b;}\n' > "$d/add.c"
    printf 'extern "C" { fn add(a:i32,b:i32)->i32; } fn main(){unsafe{assert_eq!(add(2,3),5);}}\n' > "$d/main.rs"
    cid=$(docker create --label implementation-pilot.step2.smoke=coreutils --network none --cpus 2 --memory 4g --entrypoint /bin/bash "$image" -c 'sleep 300')
    trap 'docker rm -f "$cid" >/dev/null 2>&1 || true; rm -rf "$d"' EXIT
    docker start "$cid" >/dev/null
    docker cp "$d/." "$cid:/tmp/check"
    docker exec "$cid" bash -c 'cd /tmp/check && cc -c add.c -o add.o && rustc main.rs -C link-arg=add.o -o check && ./check'
    ;;
  caddy)
    d=$(mktemp -d "$project/runs/.ffi-caddy.XXXXXX"); trap 'rm -rf "$d"' EXIT
    cat > "$d/main.go" <<'GO'
package main
/* int add(int a,int b){return a+b;} */
import "C"
func main(){if C.add(2,3)!=5 {panic("cgo mismatch")}}
GO
    cid=$(docker create --label implementation-pilot.step2.smoke=caddy --network none --cpus 2 --memory 4g --entrypoint /bin/bash "$image" -c 'sleep 300')
    trap 'docker rm -f "$cid" >/dev/null 2>&1 || true; rm -rf "$d"' EXIT
    docker start "$cid" >/dev/null
    docker cp "$d/." "$cid:/tmp/check"
    docker exec "$cid" bash -c 'cd /tmp/check && GO111MODULE=off CGO_ENABLED=1 go build -o check main.go && ./check'
    ;;
  gson)
    d=$(mktemp -d "$project/runs/.ffi-gson.XXXXXX"); trap 'rm -rf "$cid" >/dev/null 2>&1 || true; rm -rf "$d"' EXIT
    cat > "$d/Greeter.kt" <<'KT'
class Greeter { fun greet(): String = "ok" }
KT
    cat > "$d/Main.java" <<'JAVA'
public class Main { public static void main(String[] x) { if (!new Greeter().greet().equals("ok")) throw new AssertionError(); } }
JAVA
    cid=$(docker create --label implementation-pilot.step2.smoke=gson --network none --cpus 2 --memory 4g --entrypoint /bin/bash "$image" -c 'sleep 300')
    docker start "$cid" >/dev/null
    docker cp "$d/." "$cid:/tmp/check"
    docker exec "$cid" bash -c 'cd /tmp/check && kotlinc Greeter.kt -jvm-target 1.8 -d classes && javac -cp classes:/opt/kotlin/kotlinc/lib/kotlin-stdlib.jar -d classes Main.java && jar cf pilot-check.jar -C classes . && java -cp pilot-check.jar:/opt/kotlin/kotlinc/lib/kotlin-stdlib.jar Main'
    ;;
  *) echo 'usage: verify_toolchains.sh coreutils|caddy|gson IMAGE_ID' >&2; exit 2;;
esac
