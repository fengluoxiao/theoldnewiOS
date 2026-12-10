//! Pure Darwin compiler-runtime APIs whose ABI is implemented by the host.
//! Keep stateful C++/unwind code and application-owned exports in their image.
pub(crate) fn preferred(provider: &str, symbol: &str) -> bool {
    provider.rsplit('/').next() == Some("libgcc_s.1.dylib")
        && matches!(
            symbol,
            "___divsi3"
                | "___udivsi3"
                | "___modsi3"
                | "___umodsi3"
                | "___divdi3"
                | "___udivdi3"
                | "___moddi3"
                | "___umoddi3"
                | "___divmodsi4"
                | "___udivmodsi4"
                | "___divmoddi4"
                | "___udivmoddi4"
        )
}
