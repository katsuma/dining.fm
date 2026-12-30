require 'fileutils'
require 'json'
require 'time'

# How far a long script has come, as scripts/lib/progress.py tells: on stderr, and in a file that
# scripts/progress shows. Only what a Ruby script needs around the Python one that does the work.
class Progress
  # Why the script is about to exit; must not quote the conversation or a setting.
  attr_accessor :reason

  def self.folder
    return File.expand_path(ENV['PROGRESS_DIR']) unless ENV['PROGRESS_DIR'].to_s.empty?

    state = ENV['XDG_STATE_HOME'].to_s
    File.join(File.expand_path(state.empty? ? '~/.local/state' : state), 'dining.fm', 'progress')
  end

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
    now = Time.now
    @path = File.join(self.class.folder, "#{now.strftime('%Y%m%d-%H%M%S')}-#{script}-#{episode}-#{Process.pid}.json")
    @state = { script: script, episode: episode.to_s, pid: Process.pid, state: 'running', reason: nil, started: now.iso8601,
               updated: nil, finished: nil, steps: steps, step: nil, progress: nil, times: [] }
    save
  end

  def step(name)
    start = clock
    @state.merge!(step: { number: @state[:steps].index(name) + 1, total: @state[:steps].size, name: name,
                          started: Time.now.iso8601 }, progress: nil)
    head = "[#{@state[:step][:number]}/#{@state[:step][:total]}] #{name}"
    warn head
    save
    done = false
    result = yield
    done = true
    result
  ensure
    seconds = (clock - start).round(1)
    @state[:times] << { name: name, seconds: seconds, cached: false }
    warn "#{head}: #{'失敗 ' unless done}#{seconds}秒"
    save
  end

  # Environment for a process that takes the run over for as long as the block lasts.
  def hand_over
    result = yield({ 'PROGRESS_RESUME' => @path })
    take_back
    result
  end

  def finish(state, reason = nil)
    take_back if state != 'done' # the other process may have written down why
    return unless @state[:state] == 'running'

    @state.merge!(state: state, reason: reason, finished: Time.now.iso8601)
    warn "完了: 合計 #{(clock - @begun).round(1)}秒" if state == 'done'
    save
  end

  private

  def clock = Process.clock_gettime(Process::CLOCK_MONOTONIC)

  def take_back
    @state = JSON.parse(File.read(@path), symbolize_names: true).merge(pid: Process.pid)
  rescue SystemCallError, JSON::ParserError
    nil # goes on with what is known here
  end

  def save
    @state[:updated] = Time.now.iso8601
    FileUtils.mkdir_p(File.dirname(@path))
    File.write("#{@path}.tmp", "#{JSON.pretty_generate(@state)}\n")
    File.rename("#{@path}.tmp", @path)
  rescue SystemCallError => e
    warn "WARNING: 進み具合をファイルに書けません: #{e.class}" unless @warned
    @warned = true
  end
end
