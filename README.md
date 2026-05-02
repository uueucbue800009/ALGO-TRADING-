# 
Built an end-to-end algorithmic trading system in Python. Here's the quick breakdown:

- Strategy: EMA crossover (20 & 50 period) on 14 US equities, Nasdaq stocks
- Execution: Automated long & short orders via Alpaca brokerage API
- Risk Management: Trailing stop loss with retry logic & position recovery
- Validation: Custom backtesting engine win rate, drawdown, profit factor

Every component mirrors what quant desks and prop trading firms actually use:
→ Signal generation → Order execution → Risk controls → Performance attribution

For me, this wasn't just a coding exercise.
It was applied corporate finance — capital allocation, downside protection, and data-driven decision making under uncertainty.
