use dedup_adjacent::dedup_adjacent;
#[test] fn cases() {
 assert_eq!(dedup_adjacent(&[]), vec![]);
 assert_eq!(dedup_adjacent(&[1,1,2,2,1,1]), vec![1,2,1]);
 assert_eq!(dedup_adjacent(&[-1,-1,-1]), vec![-1]);
 assert_eq!(dedup_adjacent(&[1,2,3]), vec![1,2,3]);
}
