pub fn append_and_count(s: &mut String) -> usize {
    let view = &s[..];
    s.push('!');
    view.len() + 1
}
pub fn label(n: Option<u8>) -> &'static str {
    match n { Some(0) => "zero", None => "none" }
}
