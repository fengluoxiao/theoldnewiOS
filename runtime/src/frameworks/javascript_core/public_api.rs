/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
use super::*;
pub(super) fn geometry(env: &mut Environment, context: id, fields: &[(&str, f64)]) -> id {
    let values = fields
        .iter()
        .map(|&(k, v)| {
            (
                k.to_owned(),
                Wire::Dictionary(dict([
                    ("kind", Wire::String("number".into())),
                    ("value", Wire::Real(v)),
                ])),
            )
        })
        .collect();
    make(
        env,
        context,
        Wire::Dictionary(dict([
            ("kind", Wire::String("dictionary".into())),
            ("value", Wire::Dictionary(values)),
        ])),
    )
}
pub(super) fn field(env: &mut Environment, value: id, name: &str) -> f64 {
    let key = string(env, name);
    let value: id = msg![env;value valueForProperty:key];
    msg![env;value toDouble]
}
pub(super) fn compare(env: &mut Environment, value: id, other: id, operation: &str) -> bool {
    let context = env.objc.borrow::<Value>(value).context;
    let wire = wire(env, context, other);
    value_command(env, value, operation, dict([("value", wire)]))
        .1
        .get("bool")
        .and_then(Wire::as_boolean)
        .unwrap_or(false)
}
