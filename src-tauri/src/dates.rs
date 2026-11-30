use jiff::{tz::{Offset, TimeZone}, Span, Timestamp};

pub fn utc_now() -> String {
    format_utc(Timestamp::now())
}

pub fn format_utc(timestamp: Timestamp) -> String {
    // Keep the UTC suffix and fractional-second format used by the archive.
    let nanoseconds = timestamp.subsec_nanosecond();
    let precision = if nanoseconds == 0 { 0 }
        else if nanoseconds % 1_000_000 == 0 { 3 }
        else if nanoseconds % 1_000 == 0 { 6 }
        else { 9 };
    format!("{:.precision$}", timestamp.display_with_offset(Offset::UTC))
}

pub fn subtract_utc_months(timestamp: Timestamp, months: u32) -> Result<Timestamp, jiff::Error> {
    let span = Span::new().try_months(months)?;
    Ok(timestamp.to_zoned(TimeZone::UTC).checked_sub(span)?.timestamp())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn archive_timestamps_keep_their_utc_format_and_precision() {
        for value in [
            "2024-02-29T14:00:00+00:00",
            "2024-02-29T14:00:00.120+00:00",
            "2024-02-29T14:00:00.120400+00:00",
            "2024-02-29T14:00:00.120400002+00:00",
        ] {
            assert_eq!(format_utc(value.parse().unwrap()), value);
        }
    }

    #[test]
    fn subtracting_calendar_months_clamps_to_the_last_day_of_the_month() {
        let timestamp = "2024-03-31T14:15:16.123+00:00".parse().unwrap();
        let cutoff = subtract_utc_months(timestamp, 1).unwrap();
        assert_eq!(format_utc(cutoff), "2024-02-29T14:15:16.123+00:00");
    }
}
