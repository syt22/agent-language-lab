# Fixed experiment image recipes

Coreutils and Caddy recipes retain the pinned official image unchanged because its required Rust/Go and C compilers are already present. Gson is intentionally not buildable until the fixed Kotlin 1.6.21 official compiler archive is complete and verified. Its recipe copies the official compiler archive and the project-local Surefire cache; `prepare_surefire_cache.sh` adds Maven Central local provenance markers for offline Maven resolution.
