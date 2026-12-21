use compile_fix::{append_and_count,label};
#[test] fn behavior() { let mut s=String::from("abc"); assert_eq!(append_and_count(&mut s),4); assert_eq!(s,"abc!"); assert_eq!(label(Some(0)),"zero"); assert_eq!(label(Some(1)),"other"); assert_eq!(label(None),"none"); }
