import unittest
from datetime import date

from backtest.vgt_universe import name_key, resolve_holding
from collectors.nport import portfolio_xml


class VgtUniverseTest(unittest.TestCase):
    def test_portfolio_read_requires_the_exact_fund_series_and_common_equity(self):
        xml = """
        <edgarSubmission xmlns="urn:example">
          <formData>
            <genInfo><seriesId>S123</seriesId><repPdEnd>2025-08-31</repPdEnd>
              <repPdDate>2024-11-30</repPdDate></genInfo>
            <invstOrSecs>
              <invstOrSec><name>EXAMPLE CORP</name><title>Common stock</title><cusip>123456789</cusip>
                <identifiers><ticker value="EX"/></identifiers><valUSD>1234</valUSD><assetCat>EC</assetCat>
              </invstOrSec>
              <invstOrSec><name>Cash</name><valUSD>2345</valUSD><assetCat>STIV</assetCat></invstOrSec>
            </invstOrSecs>
          </formData>
        </edgarSubmission>
        """
        self.assertIsNone(portfolio_xml(xml, "S456"))
        effective, holdings = portfolio_xml(xml, "S123")
        self.assertEqual(effective, date(2024, 11, 30))
        self.assertEqual([(row["ticker"], row["value_usd"]) for row in holdings], [("EX", 1234.0)])

    def test_exact_normalized_name_does_not_resolve_multiple_issuers(self):
        holding = {"ticker": "", "name": "Example Corporation"}
        first = "EX", "1", "Example Corp."
        second = "EXB", "2", "Example Inc."
        key = name_key(holding["name"])
        self.assertEqual(resolve_holding(holding, {key: {first}}, {}), first)
        self.assertIsNone(resolve_holding(holding, {key: {first, second}}, {}))


if __name__ == "__main__":
    unittest.main()
