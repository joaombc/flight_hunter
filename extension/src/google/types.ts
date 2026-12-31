/** What could be read from the page. Anything missing is left for the user to fill in. */
export interface FoundSearch {
  origin?: string;
  destination?: string;
  departure_date?: string;
  return_date?: string | null;
  adults?: number;
  children?: number;
  infants_in_seat?: number;
  infants_on_lap?: number;
  cabin?: "economy" | "premium_economy" | "business" | "first";
  max_stops?: number;
  reference_price?: number;
  reference_currency?: string;
}
