require 'fileutils'
require 'json'
require 'monitor'
require 'time'

# How far a long script has come, as scripts/lib/progress.py tells: on stderr, and in a file that
# scripts/progress shows. Only what a Ruby script needs around the Python one that does the work.
class Progress
  BEAT = 5 # seconds between two updates of the file when nothing moves

  # Why the script is about to exit; must not quote the conversation or a setting.
  attr_accessor :reason

  def self.folder
    return File.expand_path(ENV['PROGRESS_DIR']) unless ENV['PROGRESS_DIR'].to_s.empty?

    state = ENV['XDG_STATE_HOME'].to_s
    File.join(File.expand_path(state.empty? ? '~/.local/state' : state), 'dining.fm', 'progress')
  end

  FOLDER = folder # as it is when this file is loaded

  # Everything in the block is one run of the script.
  def self.run(script, episode, steps)
    progress = new(script, episode, steps)
    begin
      result = yield progress
    rescue SystemExit => e
      e.success? ? progress.finish('done') : progress.finish('failed', progress.reason || "終了コード #{e.status}")
      raise
    rescue SignalException => e
      progress.finish('interrupted', e.is_a?(Interrupt) ? 'SIGINT' : e.message)
      raise
    rescue Exception => e # rubocop:disable Lint/RescueException -- only noted down
      progress.finish('failed', "#{e.class}。詳しくは実行した画面を参照")
      raise
    end
    progress.finish('done')
    result
  end

  def initialize(script, episode, steps)
    @begun = clock
    @lock = Monitor.new
    @lent = false # to another process, which then writes the file
    now = Time.now
    @path = File.join(FOLDER, "#{now.strftime('%Y%m%d-%H%M%S')}-#{script}-#{episode}-#{Process.pid}.json")
    @state = { script: script, episode: episode.to_s, pid: Process.pid, state: 'running', reason: nil, started: now.iso8601,
               updated: nil, finished: nil, steps: steps, step: nil, progress: nil, times: [] }
    save
    Thread.new { beat }
  end

  def step(name)
    start = clock
    @lock.synchronize do
      @state.merge!(step: { number: @state[:steps].index(name) + 1, total: @state[:steps].size, name: name,
                            started: Time.now.iso8601 }, progress: nil)
    end
    head = "[#{@state[:step][:number]}/#{@state[:step][:total]}] #{name}"
    warn head
    save
    done = false
    result = yield
    done = true
    result
  ensure
    seconds = (clock - start).round(1)
    @lock.synchronize { @state[:times] << { name: name, seconds: seconds, cached: false } }
    warn "#{head}: #{'失敗 ' unless done}#{seconds}秒"
    save
  end

  # Environment for a process that takes the run over for as long as the block lasts.
  def hand_over
    @lock.synchronize { @lent = true }
    yield({ 'PROGRESS_RESUME' => @path })
  ensure
    @lock.synchronize do
      take_back
      @lent = false
    end
  end

  def finish(state, reason = nil)
    return unless @state[:state] == 'running' # the other process may have written down why

    @lock.synchronize { @state.merge!(state: state, reason: reason, finished: Time.now.iso8601) }
    warn "完了: 合計 #{(clock - @begun).round(1)}秒" if state == 'done'
    save
  end

  private

  def clock = Process.clock_gettime(Process::CLOCK_MONOTONIC)

  def beat
    loop do
      sleep BEAT
      @lock.synchronize { save if !@lent && @state[:state] == 'running' }
    end
  end

  def take_back
    @state = JSON.parse(File.read(@path), symbolize_names: true).merge(pid: Process.pid)
  rescue SystemCallError, JSON::ParserError
    nil # goes on with what is known here
  end

  def save
    @lock.synchronize do
      @state[:updated] = Time.now.iso8601
      FileUtils.mkdir_p(File.dirname(@path))
      File.write("#{@path}.tmp", "#{JSON.pretty_generate(@state)}\n")
      File.rename("#{@path}.tmp", @path)
    end
  rescue SystemCallError => e
    warn "WARNING: 進み具合をファイルに書けません: #{e.class}" unless @warned
    @warned = true
  end
end
