//! Streaming Basalt routing-dump audit; no model, CUDA or external crates.
#![forbid(unsafe_code)]
use std::io::{self, Read, BufReader};
use std::fs::File;
use std::path::Path;
const MAX_BYTES: u64 = 64 * 1024 * 1024;
#[derive(Debug, PartialEq, Eq)]
struct Layer { records: u64, accesses: u64, repeats: u64, counts: Vec<u64>, previous: [u64; 8] }
fn invalid(message: &str) -> io::Error { io::Error::new(io::ErrorKind::InvalidData, message) }
fn audit<R: Read>(mut reader: R, size: u64, layers: usize, experts: usize, topk: usize) -> io::Result<Vec<Layer>> {
    if !(1..=64).contains(&layers) || !(1..=512).contains(&experts)
        || topk == 0 || topk > experts.min(32) {
        return Err(invalid("unsupported geometry"));
    }
    let width = 8 + 8 * topk;
    if size == 0 || size > MAX_BYTES || size % width as u64 != 0 {
        return Err(invalid("empty, oversized or truncated routing dump"));
    }
    let mut result: Vec<Layer> = (0..layers).map(|_| Layer {
        records: 0, accesses: 0, repeats: 0, counts: vec![0; experts], previous: [0; 8]
    }).collect();
    let mut record = [0u8; 8 + 8 * 32];
    for _ in 0..size / width as u64 {
        reader.read_exact(&mut record[..width])?;
        let word = |offset: usize| -> [u8; 4] {
            [record[offset], record[offset+1], record[offset+2], record[offset+3]]
        };
        let l = i32::from_le_bytes(word(0));
        let k = i32::from_le_bytes(word(4));
        if l < 0 || l as usize >= layers || k != topk as i32 {
            return Err(invalid("invalid layer or top-k"));
        }
        let row = &mut result[l as usize];
        let mut seen = [0u64; 8];
        for j in 0..topk {
            let id = i32::from_le_bytes(word(8 + 4*j));
            let weight = f32::from_le_bytes(word(8 + 4*topk + 4*j));
            if id < 0 || id as usize >= experts || !weight.is_finite() {
                return Err(invalid("invalid expert or weight"));
            }
            let e = id as usize;
            let word = e / 64;
            let bit = 1u64 << (e % 64);
            if seen[word] & bit != 0 { return Err(invalid("duplicate expert")); }
            seen[word] |= bit;
            row.counts[e] += 1;
            if row.previous[word] & bit != 0 { row.repeats += 1; }
        }
        row.previous = seen;
        row.records += 1;
        row.accesses += topk as u64;
    }
    if reader.read(&mut record[..1])? != 0 {
        return Err(invalid("routing dump grew during read"));
    }
    if result[0].records == 0 || result.iter().any(|r| r.records != result[0].records) {
        return Err(invalid("incomplete or unequal layer coverage"));
    }
    Ok(result)
}
fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    if args.len() != 1 {
        return Err("usage: routing-audit <Qwen4 routing dump>".into());
    }
    let file = File::open(Path::new(&args[0]))?;
    let metadata = file.metadata()?;
    if !metadata.is_file() { return Err("expected regular file".into()); }
    let result = audit(BufReader::with_capacity(256*1024,file),metadata.len(),40,256,8)?;
    println!("{{\"format\":\"max-routing-audit-1\",\"layers\":[");
    for (i,row) in result.iter().enumerate() {
        let counts = row.counts.iter().map(u64::to_string).collect::<Vec<_>>().join(",");
        println!("{}{{\"layer\":{},\"records\":{},\"accesses\":{},\"repeat_hits\":{},\"repeat_opportunities\":{},\"counts\":[{}]}}",
                 if i==0 {""} else {","}, i,row.records,row.accesses,row.repeats,(row.records-1)*8,counts);
    }
    println!("]}}");
    Ok(())
}
fn main() {
    if let Err(e) = run() { eprintln!("routing-audit: {e}"); std::process::exit(1); }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn record(layer:i32, ids:&[i32], weight:f32)->Vec<u8> {
        let mut v=Vec::new();
        v.extend(layer.to_le_bytes()); v.extend((ids.len() as i32).to_le_bytes());
        for id in ids {v.extend(id.to_le_bytes());}
        for _ in ids {v.extend(weight.to_le_bytes());}
        v
    }
    #[test] fn exact_counts() {
        let mut v=record(0,&[0,1],0.5);v.extend(record(0,&[1,2],0.5));
        let r=audit(&v[..],v.len() as u64,1,4,2).unwrap();
        assert_eq!(r[0].counts,vec![1,2,1,0]);assert_eq!(r[0].records,2);
        assert_eq!(r[0].accesses,4);assert_eq!(r[0].repeats,1);
    }
    #[test] fn independent_layers() {
        let mut v=record(0,&[0,1],0.5);v.extend(record(1,&[0,1],0.5));
        let r=audit(&v[..],v.len() as u64,2,4,2).unwrap();assert_eq!(r[1].repeats,0);
    }
    #[test] fn packed_bits_match_dense_reference() {
        for experts in [1usize, 63, 64, 65, 127, 128, 129, 255, 256, 257, 511, 512] {
            let k = experts.min(32);
            let mut raw = Vec::new();
            let mut counts = vec![vec![0u64; experts]; 2];
            let mut previous = vec![vec![false; experts]; 2];
            let mut repeats = [0u64; 2];
            for t in 0..96 {
                for l in 0..2 {
                    let ids: Vec<i32> = (0..k).map(|j| ((j + t * (l + 1)) % experts) as i32).collect();
                    raw.extend(record(l as i32, &ids, 0.125));
                    let mut current = vec![false; experts];
                    for e in ids {
                        let e = e as usize;
                        counts[l][e] += 1;
                        repeats[l] += u64::from(previous[l][e]);
                        current[e] = true;
                    }
                    previous[l] = current;
                }
            }
            let rows = audit(&raw[..], raw.len() as u64, 2, experts, k).unwrap();
            for l in 0..2 {
                assert_eq!(rows[l].counts, counts[l]);
                assert_eq!(rows[l].repeats, repeats[l]);
                assert_eq!(rows[l].records, 96);
                assert_eq!(rows[l].accesses, 96 * k as u64);
            }
        }
        let raw = record(0, &[63, 64, 511, 64], 0.5);
        assert!(audit(&raw[..], raw.len() as u64, 1, 512, 4).is_err());
    }
    #[test] fn rejects_bad_values() {
        for v in [record(0,&[1,1],0.5),record(0,&[-1,1],0.5),record(0,&[1,4],0.5),
                  record(0,&[1,2],f32::NAN),record(1,&[1,2],0.5)] {
            assert!(audit(&v[..],v.len() as u64,1,4,2).is_err());
        }
    }
    #[test] fn rejects_partial_or_changed_file() {
        let v=record(0,&[0,1],0.5);let n=v.len() as u64;
        assert!(audit(&v[..],n-1,1,4,2).is_err());
        assert!(audit(&v[..v.len()-1],n,1,4,2).is_err());
        let mut extra=v.clone();extra.push(0);
        assert!(audit(&extra[..],n,1,4,2).is_err());
    }
    #[test] fn rejects_coverage_and_bounds() {
        let v=record(0,&[0,1],0.5);
        assert!(audit(&v[..],v.len() as u64,2,4,2).is_err());
        assert!(audit(&v[..],MAX_BYTES+1,1,4,2).is_err());
        assert!(audit(&v[..],v.len() as u64,1,0,2).is_err());
    }
}
